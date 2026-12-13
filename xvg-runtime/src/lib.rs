use anyhow::{anyhow, Result};
use tiny_skia::{
    Color, FillRule as SkiaFillRule, LineCap as SkiaLineCap, LineJoin as SkiaLineJoin, Paint,
    Pixmap, Stroke, Transform,
};

use image::codecs::png::PngEncoder;
use image::ImageEncoder;
use std::io::Cursor;

// Re-export xvg_core types for downstream crates like xvg-wasm
pub use xvg_core::{
    crdt::{CRDOpType, CRDTEngine, CRDTOperation},
    sdf::SDFEngine,
    three_d::Scene3DEngine,
    BlendMode, CRDTEntry, File, FillRule, FillStyle, Header, LineCap, LineJoin, PathRecord,
    PathStyle, SDFLayer, Scene3DNode, StrokeStyle,
};

pub enum RenderTarget {
    Bitmap,
    Svg,
    Png,
    #[cfg(feature = "gpu")]
    GpuTexture,
}

pub enum RenderOutput {
    Bitmap(Vec<u8>),
    #[cfg(feature = "gpu")]
    GpuTexture(wgpu::Texture),
}

#[cfg(feature = "gpu")]
use wgpu;

pub struct XVGRuntime {
    file: File,
    crdt_engine: CRDTEngine,
}

impl XVGRuntime {
    /// Loads an XVG file from raw bytes.
    pub fn load(data: &[u8]) -> Result<Self> {
        let file = File::decode(data)?;
        let crdt_engine = CRDTEngine::new(1);
        Ok(Self { file, crdt_engine })
    }

    /// Implements the core rendering contract: xvg.render(width, height, target).
    pub fn render(&self, width: u32, height: u32, target: RenderTarget) -> Result<RenderOutput> {
        self.validate_render_dimensions(width, height)?;
        #[cfg(feature = "gpu")]
        if let RenderTarget::GpuTexture = target {
            return self.render_to_gpu(width, height);
        }
        match target {
            RenderTarget::Bitmap => self.render_to_bitmap(width, height),
            RenderTarget::Svg => self.extract_svg().map(RenderOutput::Bitmap),
            RenderTarget::Png => self.extract_png().map(RenderOutput::Bitmap),
            #[cfg(feature = "gpu")]
            RenderTarget::GpuTexture => self.render_to_gpu(width, height),
        }
    }

    pub fn extract(&self, format: &str) -> Result<Vec<u8>> {
        match format.to_ascii_lowercase().as_str() {
            "svg" => self.extract_svg(),
            "png" => self.extract_png(),
            _ => Err(anyhow!("Unsupported extract format: {format}")),
        }
    }

    fn validate_render_dimensions(&self, width: u32, height: u32) -> Result<()> {
        if width == 0 || height == 0 {
            return Err(anyhow!("Render dimensions must be greater than zero"));
        }
        if self.file.header.width == 0 || self.file.header.height == 0 {
            return Err(anyhow!("XVG header dimensions must be greater than zero"));
        }
        Ok(())
    }

    fn render_to_bitmap(&self, width: u32, height: u32) -> Result<RenderOutput> {
        self.validate_render_dimensions(width, height)?;
        if !self.file.sdf.is_empty() {
            return Err(anyhow!("SDF layers require the GPU SDF renderer and cannot be rasterized by this CPU runtime"));
        }
        if !self.file.scene3d.is_empty() {
            return Err(anyhow!("3D scene nodes require the GPU 3D renderer and cannot be rasterized by this CPU runtime"));
        }

        let mut pixmap =
            Pixmap::new(width, height).ok_or_else(|| anyhow!("Failed to create pixmap"))?;
        let transform = Transform::from_scale(
            width as f32 / self.file.header.width as f32,
            height as f32 / self.file.header.height as f32,
        );
        pixmap.fill(Color::from_rgba8(0, 0, 0, 0));

        for path_record in &self.file.paths {
            if !matches!(path_record.style.blend_mode, BlendMode::Normal) {
                return Err(anyhow!(
                    "Blend mode {:?} is not supported by the CPU renderer",
                    path_record.style.blend_mode
                ));
            }
            let mut pb = tiny_skia::PathBuilder::new();
            let mut it = path_record.data.chunks_exact(8);
            if let Some(first) = it.next() {
                let x = f32::from_le_bytes(first[0..4].try_into()?);
                let y = f32::from_le_bytes(first[4..8].try_into()?);
                pb.move_to(x, y);
                for seg in it {
                    let x = f32::from_le_bytes(seg[0..4].try_into()?);
                    let y = f32::from_le_bytes(seg[4..8].try_into()?);
                    pb.line_to(x, y);
                }
            } else {
                continue;
            }
            if path_record.data.len() % 8 != 0 {
                return Err(anyhow!("Path data length is not a multiple of 8 bytes"));
            }
            let path = pb.finish().ok_or_else(|| anyhow!("Failed to build path"))?;
            let path_transform = Transform::from_row(
                path_record.tf[0] as f32,
                path_record.tf[1] as f32,
                path_record.tf[2] as f32,
                path_record.tf[3] as f32,
                path_record.tf[4] as f32,
                path_record.tf[5] as f32,
            );
            let combined_transform = transform.post_concat(path_transform);
            let opacity = path_record.style.opacity.clamp(0.0, 1.0);

            if let Some(fill) = &path_record.style.fill {
                let color = color_with_opacity(fill.color, opacity);
                let mut paint = Paint::default();
                paint.set_color(color);
                paint.anti_alias = true;
                let fill_rule = match fill.rule {
                    FillRule::NonZero => SkiaFillRule::Winding,
                    FillRule::EvenOdd => SkiaFillRule::EvenOdd,
                };
                pixmap.fill_path(&path, &paint, fill_rule, combined_transform, None);
            }

            if let Some(stroke) = &path_record.style.stroke {
                let color = color_with_opacity(stroke.color, opacity);
                let mut paint = Paint::default();
                paint.set_color(color);
                paint.anti_alias = true;
                let mut stroke_style = Stroke::default();
                stroke_style.width = stroke.width;
                stroke_style.line_cap = match stroke.cap {
                    LineCap::Butt => SkiaLineCap::Butt,
                    LineCap::Round => SkiaLineCap::Round,
                    LineCap::Square => SkiaLineCap::Square,
                };
                stroke_style.line_join = match stroke.join {
                    LineJoin::Miter => SkiaLineJoin::Miter,
                    LineJoin::Round => SkiaLineJoin::Round,
                    LineJoin::Bevel => SkiaLineJoin::Bevel,
                };
                if !stroke.dash_array.is_empty() {
                    stroke_style.dash = Some(
                        tiny_skia::StrokeDash::new(stroke.dash_array.clone(), 0.0)
                            .ok_or_else(|| anyhow!("Invalid stroke dash array"))?,
                    );
                }
                pixmap.stroke_path(&path, &paint, &stroke_style, combined_transform, None);
            }
        }

        Ok(RenderOutput::Bitmap(pixmap.take()))
    }

    #[cfg(feature = "gpu")]
    fn render_to_gpu(&self, width: u32, height: u32) -> Result<RenderOutput> {
        self.validate_render_dimensions(width, height)?;
        let instance = wgpu::Instance::new(wgpu::InstanceDescriptor::default());
        let adapter =
            pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions::default()))
                .ok_or_else(|| anyhow!("Failed to find an appropriate adapter"))?;
        let (device, queue) = pollster::block_on(adapter.request_device(
            &wgpu::DeviceDescriptor {
                label: Some("XVG Render Device"),
                required_features: wgpu::Features::empty(),
                required_limits: wgpu::Limits::downlevel_webgl2_defaults(),
            },
            None,
        ))?;
        let texture = device.create_texture(&wgpu::TextureDescriptor {
            label: Some("XVG Render Target"),
            size: wgpu::Extent3d {
                width,
                height,
                depth_or_array_layers: 1,
            },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Rgba8UnormSrgb,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC,
            view_formats: &[],
        });
        let texture_view = texture.create_view(&wgpu::TextureViewDescriptor::default());
        let mut encoder = device.create_command_encoder(&wgpu::CommandEncoderDescriptor {
            label: Some("XVG Render Encoder"),
        });
        {
            let _render_pass = encoder.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("XVG Render Pass"),
                color_attachments: &[Some(wgpu::RenderPassColorAttachment {
                    view: &texture_view,
                    resolve_target: None,
                    ops: wgpu::Operations {
                        load: wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT),
                        store: wgpu::StoreOp::Store,
                    },
                })],
                depth_stencil_attachment: None,
                timestamp_writes: None,
                occlusion_query_set: None,
            });
        }
        queue.submit(Some(encoder.finish()));
        Ok(RenderOutput::GpuTexture(texture))
    }

    /// Merge an incoming CRDT entry and synchronize the runtime file's paths with the CRDT state.
    pub fn apply_crdt_op(&mut self, op: CRDTEntry) -> Result<()> {
        let operation_type = parse_operation_type(&op.operation_type)?;
        let operation = CRDTOperation {
            id: (u64::from(op.author) << 48) | op.lamport,
            author_id: op.author,
            lamport_timestamp: op.lamport,
            operation_type,
            payload: op.payload,
            dependencies: Vec::new(),
            timestamp: op.timestamp,
        };
        self.crdt_engine.merge_operations(&[operation])?;
        self.file.paths = self
            .crdt_engine
            .get_document_state()
            .paths
            .values()
            .filter(|path| !path.deleted)
            .map(|path| path.path_data.clone())
            .collect();
        Ok(())
    }

    fn extract_svg(&self) -> Result<Vec<u8>> {
        Ok(xvg_core::export::file_to_svg(&self.file).into_bytes())
    }

    fn extract_png(&self) -> Result<Vec<u8>> {
        let width = u32::from(self.file.header.width);
        let height = u32::from(self.file.header.height);
        self.validate_render_dimensions(width, height)?;
        let pixel_data = match self.render_to_bitmap(width, height)? {
            RenderOutput::Bitmap(data) => data,
            #[cfg(feature = "gpu")]
            RenderOutput::GpuTexture(_) => return Err(anyhow!("Cannot encode GPU texture to PNG")),
        };
        let mut buffer = Cursor::new(Vec::new());
        PngEncoder::new(&mut buffer).write_image(
            &pixel_data,
            width,
            height,
            image::ColorType::Rgba8,
        )?;
        Ok(buffer.into_inner())
    }
}

fn color_with_opacity(color: [f32; 4], opacity: f32) -> Color {
    Color::from_rgba(
        color[0].clamp(0.0, 1.0),
        color[1].clamp(0.0, 1.0),
        color[2].clamp(0.0, 1.0),
        (color[3] * opacity).clamp(0.0, 1.0),
    )
    .expect("clamped RGBA values must produce a valid color")
}

fn parse_operation_type(value: &str) -> Result<CRDOpType> {
    match value.to_ascii_lowercase().as_str() {
        "createpath" | "create_path" => Ok(CRDOpType::CreatePath),
        "updatepath" | "update_path" => Ok(CRDOpType::UpdatePath),
        "deletepath" | "delete_path" => Ok(CRDOpType::DeletePath),
        "movepath" | "move_path" => Ok(CRDOpType::MovePath),
        "updatestyle" | "update_style" => Ok(CRDOpType::UpdateStyle),
        "updatemetadata" | "update_metadata" => Ok(CRDOpType::UpdateMetadata),
        "batch" => Ok(CRDOpType::Batch),
        _ => Err(anyhow!("Unsupported CRDT operation type: {value}")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture(transform: [f64; 6]) -> Vec<u8> {
        let mut file = File::default();
        file.header = Header {
            width: 10,
            height: 10,
            ..Header::default()
        };
        file.paths.push(PathRecord {
            data: [
                0.0f32.to_le_bytes(),
                0.0f32.to_le_bytes(),
                4.0f32.to_le_bytes(),
                0.0f32.to_le_bytes(),
                0.0f32.to_le_bytes(),
                4.0f32.to_le_bytes(),
            ]
            .concat(),
            tf: transform,
            style: PathStyle {
                fill: Some(FillStyle {
                    color: [1.0, 0.0, 0.0, 1.0],
                    rule: FillRule::NonZero,
                }),
                opacity: 1.0,
                ..PathStyle::default()
            },
            original_svg: None,
            layer_id: None,
        });
        file.encode()
    }

    #[test]
    fn rejects_zero_render_dimensions() {
        let runtime = XVGRuntime::load(&fixture([1.0, 0.0, 0.0, 1.0, 0.0, 0.0])).unwrap();
        let error = match runtime.render(0, 10, RenderTarget::Bitmap) {
            Ok(_) => panic!("zero dimensions must be rejected"),
            Err(error) => error,
        };
        assert!(error.to_string().contains("greater than zero"));
    }

    #[test]
    fn renders_transformed_path_with_expected_buffer_size() {
        let runtime = XVGRuntime::load(&fixture([1.0, 0.0, 0.0, 1.0, 5.0, 0.0])).unwrap();
        let output = runtime.render(10, 10, RenderTarget::Bitmap).unwrap();
        let RenderOutput::Bitmap(pixels) = output;
        assert_eq!(pixels.len(), 10 * 10 * 4);
        assert!(pixels
            .chunks_exact(4)
            .any(|pixel| pixel[0] > 0 && pixel[3] > 0));
    }

    #[test]
    fn extracts_png_from_valid_document() {
        let runtime = XVGRuntime::load(&fixture([1.0, 0.0, 0.0, 1.0, 0.0, 0.0])).unwrap();
        let png = runtime.extract("PNG").unwrap();
        assert!(png.starts_with(b"\x89PNG\r\n\x1a\n"));
    }
}

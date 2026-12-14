const path = require('path');
const fs = require('fs');
const HtmlWebpackPlugin = require('html-webpack-plugin');
const CopyWebpackPlugin = require('copy-webpack-plugin');

const template = fs.readFileSync(path.resolve(__dirname, 'index.html'), 'utf8')
  .replace(/\s*<script type="module" src="\.\/src\/index\.js"><\/script>\s*/i, '\n');

module.exports = {
  entry: './src/index.js',
  output: { path: path.resolve(__dirname, '../dist'), filename: 'main.[contenthash:8].js', clean: true, publicPath: '' },
  experiments: { asyncWebAssembly: true },
  module: { rules: [{ test: /\.wasm$/, type: 'asset/resource' }, { test: /\.css$/i, use: ['style-loader', 'css-loader'] }] },
  plugins: [
    new HtmlWebpackPlugin({ templateContent: template, inject: 'body' }),
    new CopyWebpackPlugin({ patterns: [
      { from: 'assets', to: 'assets' },
      { from: 'styles.css', to: 'styles.css' },
      { from: 'modules/xvg_wasm_bg.wasm', to: 'modules/xvg_wasm_bg.wasm' }
    ] })
  ],
  mode: 'production'
};

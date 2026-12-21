#!/usr/bin/env node
// 统一多尺寸图标生成（深度优化方案 §12）：以 xxxhdpi 源图为准，生成全部密度档。
//
// 只用 Node 内置模块（zlib），不新增依赖；支持 8-bit RGBA / RGB 非隔行 PNG。
//
// 用法（仓库根目录）：
//   node scripts/build_icons.mjs                       # 校验并生成到 data/icons/build（不改仓库资源）
//   node scripts/build_icons.mjs --apply               # 写回 android res 的 mipmap-* 目录
//   node scripts/build_icons.mjs --source-dir X --out-dir Y
//
// 校验：生成尺寸与 Android 官方密度倍率一致（mdpi=1x, hdpi=1.5x, xhdpi=2x, xxhdpi=3x, xxxhdpi=4x）。

import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const DEFAULT_SOURCE = path.join(ROOT, 'mobile', 'android', 'app', 'src', 'main', 'res')
const DEFAULT_OUT = path.join(ROOT, 'data', 'icons', 'build')

const LAUNCHER_SIZES = { 'mdpi': 48, 'hdpi': 72, 'xhdpi': 96, 'xxhdpi': 144, 'xxxhdpi': 192 }
const FOREGROUND_SIZES = { 'mdpi': 108, 'hdpi': 162, 'xhdpi': 216, 'xxhdpi': 324, 'xxxhdpi': 432 }
const TARGETS = [
  { name: 'ic_launcher.png', sizes: LAUNCHER_SIZES },
  { name: 'ic_launcher_round.png', sizes: LAUNCHER_SIZES },
  { name: 'ic_launcher_foreground.png', sizes: FOREGROUND_SIZES },
]

// ---------- PNG 解码 ----------

const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])

function paeth(a, b, c) {
  const p = a + b - c
  const pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c)
  if (pa <= pb && pa <= pc) return a
  return pb <= pc ? b : c
}

/** 解码 PNG → { width, height, data: Uint8Array(RGBA) }。 */
export function decodePng(buffer) {
  if (!buffer.subarray(0, 8).equals(PNG_SIGNATURE)) throw new Error('不是 PNG 文件')
  let offset = 8
  let width = 0, height = 0, bitDepth = 0, colorType = 0, interlace = 0
  const idat = []
  while (offset + 8 <= buffer.length) {
    const length = buffer.readUInt32BE(offset)
    const type = buffer.toString('ascii', offset + 4, offset + 8)
    const data = buffer.subarray(offset + 8, offset + 8 + length)
    offset += 12 + length
    if (type === 'IHDR') {
      width = data.readUInt32BE(0); height = data.readUInt32BE(4)
      bitDepth = data[8]; colorType = data[9]; interlace = data[12]
    } else if (type === 'IDAT') {
      idat.push(data)
    } else if (type === 'IEND') {
      break
    }
  }
  if (bitDepth !== 8 || (colorType !== 6 && colorType !== 2) || interlace !== 0) {
    throw new Error(`仅支持 8-bit RGBA/RGB 非隔行 PNG（当前 bit=${bitDepth} color=${colorType} interlace=${interlace}）`)
  }
  const channels = colorType === 6 ? 4 : 3
  const raw = zlib.inflateSync(Buffer.concat(idat))
  const stride = width * channels
  const pixels = new Uint8Array(height * stride)
  let pos = 0
  for (let y = 0; y < height; y++) {
    const filter = raw[pos++]
    const rowStart = y * stride
    for (let x = 0; x < stride; x++) {
      const rawByte = raw[pos++]
      const a = x >= channels ? pixels[rowStart + x - channels] : 0
      const b = y > 0 ? pixels[rowStart - stride + x] : 0
      const c = y > 0 && x >= channels ? pixels[rowStart - stride + x - channels] : 0
      let value
      switch (filter) {
        case 0: value = rawByte; break
        case 1: value = rawByte + a; break
        case 2: value = rawByte + b; break
        case 3: value = rawByte + ((a + b) >> 1); break
        case 4: value = rawByte + paeth(a, b, c); break
        default: throw new Error(`未知 PNG 行过滤器: ${filter}`)
      }
      pixels[rowStart + x] = value & 0xff
    }
  }
  const rgba = new Uint8Array(width * height * 4)
  for (let i = 0, j = 0; i < width * height; i++) {
    const src = i * channels
    rgba[j++] = pixels[src]
    rgba[j++] = pixels[src + 1]
    rgba[j++] = pixels[src + 2]
    rgba[j++] = channels === 4 ? pixels[src + 3] : 255
  }
  return { width, height, data: rgba }
}

// ---------- PNG 编码 ----------

const CRC_TABLE = (() => {
  const table = new Uint32Array(256)
  for (let n = 0; n < 256; n++) {
    let c = n
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    table[n] = c >>> 0
  }
  return table
})()

function crc32(buffer) {
  let c = 0xffffffff
  for (let i = 0; i < buffer.length; i++) c = CRC_TABLE[(c ^ buffer[i]) & 0xff] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

function chunk(type, data) {
  const length = Buffer.alloc(4)
  length.writeUInt32BE(data.length, 0)
  const typeBuf = Buffer.from(type, 'ascii')
  const crcBuf = Buffer.alloc(4)
  crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0)
  return Buffer.concat([length, typeBuf, data, crcBuf])
}

/** 编码 RGBA → PNG（行过滤 0）。 */
export function encodePng(width, height, rgba) {
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(width, 0); ihdr.writeUInt32BE(height, 4)
  ihdr[8] = 8; ihdr[9] = 6; ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0
  const raw = Buffer.alloc(height * (1 + width * 4))
  let pos = 0
  for (let y = 0; y < height; y++) {
    raw[pos++] = 0
    for (let x = 0; x < width * 4; x++) raw[pos++] = rgba[y * width * 4 + x]
  }
  return Buffer.concat([
    PNG_SIGNATURE,
    chunk('IHDR', ihdr),
    chunk('IDAT', zlib.deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ])
}

// ---------- 缩放（预乘 alpha 双线性） ----------

export function resizeRgba(source, srcW, srcH, dstW, dstH) {
  const out = new Uint8Array(dstW * dstH * 4)
  const sample = (fx, fy) => {
    const x = Math.min(Math.max(fx, 0), srcW - 1)
    const y = Math.min(Math.max(fy, 0), srcH - 1)
    const x0 = Math.floor(x), y0 = Math.floor(y)
    const x1 = Math.min(x0 + 1, srcW - 1), y1 = Math.min(y0 + 1, srcH - 1)
    const tx = x - x0, ty = y - y0
    const row0 = y0 * srcW * 4, row1 = y1 * srcW * 4
    const w = [(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty]
    const idx = [row0 + x0 * 4, row0 + x1 * 4, row1 + x0 * 4, row1 + x1 * 4]
    let r = 0, g = 0, b = 0, a = 0
    for (let k = 0; k < 4; k++) {
      const alpha = source[idx[k] + 3] / 255
      r += source[idx[k]] * alpha * w[k]
      g += source[idx[k] + 1] * alpha * w[k]
      b += source[idx[k] + 2] * alpha * w[k]
      a += alpha * w[k]
    }
    if (a <= 0.0001) return [0, 0, 0, 0]
    return [Math.round(r / a), Math.round(g / a), Math.round(b / a), Math.round(a * 255)]
  }
  for (let y = 0; y < dstH; y++) {
    for (let x = 0; x < dstW; x++) {
      const px = sample((x + 0.5) * srcW / dstW - 0.5, (y + 0.5) * srcH / dstH - 0.5)
      const base = (y * dstW + x) * 4
      out[base] = px[0]; out[base + 1] = px[1]; out[base + 2] = px[2]; out[base + 3] = px[3]
    }
  }
  return out
}

// ---------- 主流程 ----------

function parseArgs(argv) {
  const args = { apply: false, source: DEFAULT_SOURCE, out: '', help: false }
  for (let i = 0; i < argv.length; i++) {
    const item = argv[i]
    if (item === '--apply') args.apply = true
    else if (item === '--help' || item === '-h') args.help = true
    else if (item === '--source-dir') args.source = path.resolve(argv[++i] || '')
    else if (item === '--out-dir') args.out = path.resolve(argv[++i] || '')
  }
  if (!args.out) args.out = args.apply ? args.source : DEFAULT_OUT
  return args
}

export function buildIcons({ sourceDir = DEFAULT_SOURCE, outDir = DEFAULT_OUT } = {}) {
  const written = []
  for (const target of TARGETS) {
    const sourcePath = path.join(sourceDir, 'mipmap-xxxhdpi', target.name)
    if (!fs.existsSync(sourcePath)) continue
    const decoded = decodePng(fs.readFileSync(sourcePath))
    for (const [density, size] of Object.entries(target.sizes)) {
      const rgba = (decoded.width === size && decoded.height === size)
        ? decoded.data
        : resizeRgba(decoded.data, decoded.width, decoded.height, size, size)
      const output = path.join(outDir, `mipmap-${density}`, target.name)
      fs.mkdirSync(path.dirname(output), { recursive: true })
      fs.writeFileSync(output, encodePng(size, size, rgba))
      written.push({ file: output, width: size, height: size, density })
    }
  }
  return written
}

function main() {
  const args = parseArgs(process.argv.slice(2))
  if (args.help) {
    console.log('用法: node scripts/build_icons.mjs [--apply] [--source-dir DIR] [--out-dir DIR]')
    return 0
  }
  const written = buildIcons({ sourceDir: args.source, outDir: args.out })
  if (!written.length) {
    console.error(`[icons] 未找到源图：${path.join(args.source, 'mipmap-xxxhdpi')}`)
    return 1
  }
  for (const item of written) {
    console.log(`[icons] ${item.width}x${item.height} ${item.density} → ${path.relative(ROOT, item.file)}`)
  }
  console.log(`[icons] 完成：${written.length} 个图标 → ${args.out}${args.apply ? '（已写回资源目录）' : ''}`)
  return 0
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = main()
}

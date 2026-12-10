import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const DESKTOP_ROOT = path.resolve(__dirname, '..');
const WEB_DIST_SRC = path.resolve(DESKTOP_ROOT, '../web/dist');
const WEB_DIST_DST = path.join(DESKTOP_ROOT, 'web-dist');

function removeDirRecursive(targetDir) {
  if (!fs.existsSync(targetDir)) {
    return;
  }
  for (const entry of fs.readdirSync(targetDir, { withFileTypes: true })) {
    const fullPath = path.join(targetDir, entry.name);
    if (entry.isDirectory()) {
      removeDirRecursive(fullPath);
    } else {
      fs.unlinkSync(fullPath);
    }
  }
  fs.rmdirSync(targetDir);
}

function copyDirRecursive(srcDir, dstDir) {
  fs.mkdirSync(dstDir, { recursive: true });
  const entries = fs.readdirSync(srcDir, { withFileTypes: true });
  for (const entry of entries) {
    const srcPath = path.join(srcDir, entry.name);
    const dstPath = path.join(dstDir, entry.name);
    if (entry.isDirectory()) {
      copyDirRecursive(srcPath, dstPath);
    } else if (entry.isFile()) {
      fs.copyFileSync(srcPath, dstPath);
    }
  }
}

function main() {
  const allowMissing = process.argv.includes('--allow-missing');
  const indexHtml = path.join(WEB_DIST_SRC, 'index.html');

  if (!fs.existsSync(indexHtml)) {
    if (allowMissing) {
      removeDirRecursive(WEB_DIST_DST);
      fs.mkdirSync(WEB_DIST_DST, { recursive: true });
      console.warn('[prepare-web] apps/web/dist not found; created empty web-dist placeholder.');
      return;
    }
    console.error(
      `[prepare-web] Missing ${indexHtml}. Build apps/web first (npm run build in apps/web).`,
    );
    process.exit(1);
  }

  removeDirRecursive(WEB_DIST_DST);
  copyDirRecursive(WEB_DIST_SRC, WEB_DIST_DST);
  console.log(`[prepare-web] Copied ${WEB_DIST_SRC} -> ${WEB_DIST_DST}`);
}

main();

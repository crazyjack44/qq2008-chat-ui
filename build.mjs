import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import esbuild from 'esbuild';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const argv = process.argv.slice(2);

function readFlagValue(flag) {
  const idx = argv.indexOf(flag);
  if (idx >= 0 && idx + 1 < argv.length) {
    return argv[idx + 1];
  }
  const prefix = `${flag}=`;
  const hit = argv.find((a) => a.startsWith(prefix));
  return hit ? hit.slice(prefix.length) : '';
}

const deployPlugin = argv.includes('--deploy') || argv.includes('--with-server');
const withServer = argv.includes('--with-server');
const pluginDirFlag = readFlagValue('--plugin-dir');
const pythonFlag = readFlagValue('--python') || process.env.QQ2008_PYTHON_BIN || '';
const pluginDir = path.resolve(
  pluginDirFlag
    || process.env.QQ2008_PLUGIN_DIR
    || path.join(os.homedir(), '.gemini', 'config', 'plugins', 'qq2008-chat'),
);
const pluginAssetsDir = path.join(pluginDir, 'assets');

const assetsJsonPath = path.join(__dirname, 'assets-processed', 'assets.json');
const cssPath = path.join(__dirname, 'src', 'styles.css');
const templatePath = path.join(__dirname, 'src', 'template.html');
const entryPath = path.join(__dirname, 'src', 'app.ts');

if (!fs.existsSync(assetsJsonPath)) {
  throw new Error(`Missing processed assets JSON: ${assetsJsonPath}`);
}

const styles = await esbuild.build({ entryPoints: [cssPath], bundle: true, charset: 'utf8', write: false });
const css = styles.outputFiles[0].text;
const rawAssetsJson = fs.readFileSync(assetsJsonPath, 'utf8');
// Prevent premature </script> closing if ever encountered
const safeAssetsJson = rawAssetsJson.replace(/<\//g, '<\\/');
const template = fs.readFileSync(templatePath, 'utf8');

const bundled = await esbuild.build({
  entryPoints: [entryPath],
  bundle: true,
  format: 'esm',
  minify: true,
  target: ['es2020'],
  write: false,
  logLevel: 'info',
});

const jsCode = bundled.outputFiles[0].text.replace(/<\/script/gi, '<\\/script');

const html = template
  .replace('/*__INLINE_CSS__*/', () => css)
  .replace('/*__INLINE_ASSETS__*/', () => safeAssetsJson)
  .replace('/*__INLINE_JS__*/', () => jsCode);

const distDir = path.join(__dirname, 'dist');
fs.mkdirSync(distDir, { recursive: true });
const distHtml = path.join(distDir, 'app.html');
fs.writeFileSync(distHtml, html, 'utf8');

if (deployPlugin) {
  if (withServer) {
    const pluginServer = path.join(pluginDir, 'server');
    const srcServer = path.join(__dirname, 'server');
    fs.mkdirSync(pluginServer, { recursive: true });
    for (const file of ['codex_bridge.py', 'mcp_server.py']) {
      fs.copyFileSync(path.join(srcServer, file), path.join(pluginServer, file));
    }
    const srcAdapters = path.join(srcServer, 'adapters');
    if (fs.existsSync(srcAdapters)) {
      const dstAdapters = path.join(pluginServer, 'adapters');
      fs.mkdirSync(dstAdapters, { recursive: true });
      for (const entry of fs.readdirSync(srcAdapters, { withFileTypes: true })) {
        if (entry.isFile() && entry.name.endsWith('.py')) {
          fs.copyFileSync(path.join(srcAdapters, entry.name), path.join(dstAdapters, entry.name));
        }
      }
    }

    const srcPlugin = path.join(__dirname, 'plugin');
    if (fs.existsSync(srcPlugin)) {
      fs.mkdirSync(pluginDir, { recursive: true });
      const manifestSrc = path.join(srcPlugin, 'plugin.json');
      if (fs.existsSync(manifestSrc)) {
        fs.copyFileSync(manifestSrc, path.join(pluginDir, 'plugin.json'));
      }
      const mcpSrc = path.join(srcPlugin, 'mcp_config.json');
      if (fs.existsSync(mcpSrc)) {
        const mcpCfg = JSON.parse(fs.readFileSync(mcpSrc, 'utf8'));
        if (pythonFlag && mcpCfg?.mcpServers?.qq2008_chat) {
          mcpCfg.mcpServers.qq2008_chat.command = pythonFlag;
        }
        fs.writeFileSync(path.join(pluginDir, 'mcp_config.json'), JSON.stringify(mcpCfg, null, 2) + '\n', 'utf8');
      }
      const logoSrc = path.join(srcPlugin, 'assets', 'logo.svg');
      if (fs.existsSync(logoSrc)) {
        fs.mkdirSync(pluginAssetsDir, { recursive: true });
        fs.copyFileSync(logoSrc, path.join(pluginAssetsDir, 'logo.svg'));
      }
    }
    console.log('Updated QQ 2008 MCP server and plugin manifests in ' + pluginDir);
  }
  fs.mkdirSync(pluginAssetsDir, { recursive: true });
  fs.writeFileSync(path.join(pluginAssetsDir, 'app.html'), html, 'utf8');
}

const sizeKb = (Buffer.byteLength(html, 'utf8') / 1024).toFixed(1);
console.log('Built dist/app.html' + (deployPlugin ? ' and deployed plugin assets/app.html' : '') + ' (' + sizeKb + ' KiB)');

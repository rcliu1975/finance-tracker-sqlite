#!/usr/bin/env node

const fs = require("fs");
const path = require("path");

const cwd = process.cwd();

function parseArgs(argv) {
  const options = {
    envFile: path.join(cwd, ".env"),
    output: path.join(cwd, "app-config.js")
  };

  for (let index = 2; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--env-file" && argv[index + 1]) {
      options.envFile = path.resolve(cwd, argv[index + 1]);
      index += 1;
      continue;
    }
    if (arg === "--output" && argv[index + 1]) {
      options.output = path.resolve(cwd, argv[index + 1]);
      index += 1;
    }
  }

  return options;
}

function parseEnvFile(filePath) {
  const values = {};
  const input = fs.readFileSync(filePath, "utf8").replace(/^\uFEFF/, "");

  input.split(/\r?\n/).forEach((line) => {
    const text = line.trim();
    if (!text || text.startsWith("#")) {
      return;
    }
    const separatorIndex = text.indexOf("=");
    if (separatorIndex < 0) {
      return;
    }
    const key = text.slice(0, separatorIndex).trim();
    const rawValue = text.slice(separatorIndex + 1).trim();
    values[key] = rawValue.replace(/^['"]|['"]$/g, "");
  });

  return values;
}

function readConfig(options) {
  if (fs.existsSync(options.envFile)) {
    return parseEnvFile(options.envFile);
  }

  if (fs.existsSync(options.output)) {
    console.log(`略過產生：找不到 ${path.basename(options.envFile)}，保留既有 ${path.basename(options.output)}。`);
    process.exit(0);
  }

  throw new Error(`找不到 ${path.basename(options.envFile)}，也沒有既有 ${path.basename(options.output)} 可沿用。`);
}

function requireKeys(config, keys) {
  const missing = keys.filter((key) => !String(config[key] || "").trim());
  if (missing.length) {
    throw new Error(`缺少必要設定：${missing.join(", ")}`);
  }
}

function toBoolean(value, fallback = false) {
  const text = String(value || "").trim().toLowerCase();
  if (!text) {
    return fallback;
  }
  return text === "1" || text === "true" || text === "yes" || text === "on";
}

function toInteger(value, fallback) {
  const parsed = Number.parseInt(String(value || "").trim(), 10);
  return Number.isInteger(parsed) ? parsed : fallback;
}

function writeConfigFile(outputPath, config) {
  const appRuntime = {
    storageBackend: "sqlite",
    localUserId: String(config.APP_LOCAL_USER_ID || "local-user").trim() || "local-user",
    sqliteSeedPath: String(config.APP_SQLITE_SEED_PATH || "").trim(),
    sqliteApiBaseUrl: String(config.APP_SQLITE_API_BASE_URL || "").trim()
  };

  const content = `// 此檔案由 scripts/generate-app-config.js 產生，請勿手動編輯。\nexport const appRuntime = ${JSON.stringify(appRuntime, null, 2)};\n`;
  fs.writeFileSync(outputPath, content, "utf8");
  console.log(`已產生 ${path.relative(cwd, outputPath)}。`);
}

function main() {
  const options = parseArgs(process.argv);
  const config = readConfig(options);
  writeConfigFile(options.output, config);
}

try {
  main();
} catch (error) {
  console.error(error.message || error);
  process.exit(1);
}

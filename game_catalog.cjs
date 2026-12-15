'use strict';
// Run only the installed CN client library. No launcher scripts or game account data.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const [build, operation] = process.argv.slice(2);

async function catalog() {
  const {CUtils} = require(path.join(build, 'resources/app.asar.unpacked/node_modules/napi-cutils/build/Release/cutils.node'));
  const sdk = new CUtils();
  const config = JSON.parse(sdk.extApi1(path.join(build, 'res/app_config.dat')));
  if (String(config.gameId) !== '35' || config.channelCode !== 'C000' || !/^[0-9a-f]{32}$/.test(config.launcherId)) {
    process.exitCode = 2;
    return;
  }
  sdk.extApi2(config.secretKey, config.appId, config.channelCode);
  const query = new URLSearchParams({launcherId: config.launcherId, uid: ''}).toString();
  const timestamp = String(Date.now());
  const id = crypto.randomUUID();
  const version = path.basename(build);
  const headers = {
    timestamp, sign: sdk.extApi3(timestamp + query), lang: 'zh-CN',
    'grp-app-id': config.appId, 'grp-channel-code': config.channelCode, 'grp-sub-channel-code': 'SC000',
    'device-id': id, 'grp-trace-id': id, 'grp-client-info': '{}', 'grp-platform': 'Launcher',
    'sdk-version': version, 'channel-sdk-version': version, 'grp-launcher-version-code': version,
  };
  const url = 'https://api-grp.manjuu.com/pc-launcher/client/gameversion/packageconfig?' + query;
  const response = await fetch(url, { headers, redirect: 'error', signal: AbortSignal.timeout(10000) });
  if (!response.ok) throw new Error();
  const parts = [];
  let size = 0;
  for await (const part of response.body) {
    size += part.length;
    if (size > 1024 * 1024) throw new Error();
    parts.push(part);
  }
  const reply = JSON.parse(Buffer.concat(parts));
  if (reply.code !== 0 || !reply.data?.released) throw new Error();
  process.stdout.write(JSON.stringify({released: reply.data.released, preload: reply.data.preload}));
}

function readIndex() {
  // Read only the format parameters as data from the local ASAR, never evaluate its contents.
  const archive = fs.readFileSync(path.join(build, 'resources/app.asar'));
  const header = JSON.parse(archive.toString('utf8', 16, 16 + archive.readUInt32LE(12)));
  const main = header.files['main.js'];
  const start = 8 + archive.readUInt32LE(4) + Number(main.offset);
  const source = archive.toString('utf8', start, start + main.size);
  const format = source.match(/"HM":"([^"\\]{16,32})","rs":"([^"\\]{16})"/);
  if (!format) throw new Error();
  const key = Buffer.from(format[1]);
  const reader = crypto.createDecipheriv(`aes-${key.length * 8}-cbc`, key, Buffer.from(format[2]));
  const input = Buffer.from(fs.readFileSync(0, 'ascii'), 'base64');
  process.stdout.write(Buffer.concat([reader.update(input), reader.final()]));
}

async function main() {
  if (operation === 'catalog') await catalog();
  else if (operation === 'index') readIndex();
  else throw new Error();
}

main().catch(() => { process.exitCode = 1; });

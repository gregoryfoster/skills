#!/usr/bin/env node
// A Speech Dispatcher module that takes as long as speech does. guidepup's own
// says every utterance is finished at once, so nothing is ever cut off and its
// log holds words nobody would hear (guidepup/guidepup#205). This one waits
// 170 words a minute, and tells its listener when it is stopped midway.
import fs from "node:fs";
import net from "node:net";
import readline from "node:readline";

const socketPath = process.env.GUIDEPUP_ORCA_SPEECH_SOCKET;
const clients = new Set();
fs.rmSync(socketPath, { force: true });
net
  .createServer((socket) => {
    clients.add(socket);
    socket.write(`${JSON.stringify({ type: "ready" })}\n`);
    for (const gone of ["close", "error"]) socket.on(gone, () => clients.delete(socket));
  })
  .listen(socketPath);
const tell = (type, data) => {
  for (const socket of clients) socket.write(`${JSON.stringify({ type, data })}\n`);
};
const reply = (text) => process.stdout.write(`${text}\n`);

let speaking = null;
let data = null; // the lines of a block being received
let then = null;

const done = (type, code) => {
  if (!speaking) return;
  clearTimeout(speaking.timer);
  // As "speech", because guidepup's client passes on nothing but that and stop.
  if (type === "cut") {
    const heard = (Date.now() - speaking.from) / speaking.ms;
    tell("speech", `[cut at ${Math.round(heard * 100)}%] ${speaking.text}`);
  }
  speaking = null;
  reply(code);
};
const speak = (text) => {
  const words = text.replace(/<[^>]+>/g, " ").trim();
  const ms = Math.max(200, (words.split(/\s+/).length / 170) * 60000);
  tell("speech", words);
  reply("200 OK SPEAKING");
  reply("701 BEGIN");
  speaking = { text: words, from: Date.now(), ms };
  speaking.timer = setTimeout(() => done("end", "702 END"), ms);
};
const BLOCKS = {
  AUDIO: ["207 OK RECEIVING AUDIO SETTINGS", () => reply("203 OK AUDIO SETTINGS RECEIVED")],
  LOGLEVEL: ["207 OK RECEIVING LOGLEVEL SETTINGS", () => reply("203 OK LOG LEVEL SET")],
  SET: ["203 OK RECEIVING SETTINGS", () => reply("203 OK SETTINGS RECEIVED")],
};
for (const name of ["SPEAK", "CHAR", "KEY", "SOUND_ICON"]) BLOCKS[name] = ["202 OK SEND DATA", speak];

for await (const line of readline.createInterface({ input: process.stdin })) {
  if (data) {
    if (line === ".") {
      const text = data.join("\n");
      data = null;
      then(text);
    } else data.push(line === ".." ? "." : line);
  } else if (line === "INIT") reply("299 OK LOADED SUCCESSFULLY");
  else if (line === "LIST VOICES") reply("200 OK VOICE LIST SENT");
  else if (line === "STOP") done("cut", "703 STOP");
  else if (line === "PAUSE") done("cut", "704 PAUSE");
  else if (line === "QUIT") {
    reply("210 OK QUIT");
    process.exit(0);
  } else if (BLOCKS[line]) {
    const [ok, act] = BLOCKS[line];
    reply(ok);
    data = [];
    then = act;
  } else reply("300 ERR UNKNOWN COMMAND");
}

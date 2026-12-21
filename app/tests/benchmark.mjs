// node app/tests/benchmark.mjs screenshot.png erwartung.vision.json
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { benchmark, importScene, infer, structuralScore } from "../src/reference/scene.ts";
import { defaults, detect, suggest } from "../src/reference/detect.ts";
import { isText } from "../src/reference/layout.ts";

const [file,annotation]=process.argv.slice(2);
if (!file || !annotation) throw Error("Bitte PNG und ref2ui-Szene als Argumente angeben.");
const root=fileURLToPath(new URL("../../",import.meta.url));
const local=root+(process.platform==="win32"?".venv/Scripts/python.exe":".venv/bin/python");
const py=process.env.PYTHON || (existsSync(local)?local:"python");
const input=readFileSync(file);
const buffer=execFileSync(py,["-c",`
from PIL import Image
import sys,io,struct
image=Image.open(io.BytesIO(sys.stdin.buffer.read()))
assert image.format=="PNG" and image.width*image.height<=16777216
sys.stdout.buffer.write(struct.pack("<II",*image.size)+image.convert("RGBA").tobytes())`],
{input,maxBuffer:70*1024*1024});
const p={width:buffer.readUInt32LE(),height:buffer.readUInt32LE(4),data:buffer.subarray(8)};
const reco=JSON.parse(execFileSync(py,[root+"app/server/scene.py","--fresh"],{input,encoding:"utf8"}));
if (reco.error || reco.warning) throw Error(reco.error||reco.warning);
const base=detect(p,{...defaults,mode:suggest(p)});
const actual=infer(p,reco.words,undefined,reco.regions);
const expected=importScene(p,JSON.parse(readFileSync(annotation,"utf8")));
const texts=actual.filter(isText),labels=expected.filter(isText);
console.log(JSON.stringify({cache:false,words:reco.words.length,
  baseline:benchmark(base,expected),textBoxes:benchmark(texts,labels),
  ...structuralScore(actual,expected)},null,2));

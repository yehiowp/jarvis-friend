"""下載兩份官方模型並核對本次驗收所用的固定 SHA-256。"""
import hashlib
from pathlib import Path
import shutil
import tarfile
import tempfile
from urllib.request import urlopen

SPEAKER="https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx"
SOURCE="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"
EXPECTED={
 "speaker.onnx":"e6af4d4c444f3dab01d991bb9b7d5af98eb979e329f6c8880a19d5553561ed25",
 "asr.onnx":"c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
 "tokens.txt":"f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
 "asr.tar.bz2":"7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e",
}
def matches(path):
 if not path.is_file() or path.name not in EXPECTED:return False
 h=hashlib.sha256()
 with path.open('rb') as f:
  for b in iter(lambda:f.read(1<<20),b''):h.update(b)
 return h.hexdigest()==EXPECTED[path.name]

def download(url,dest,cap):
 print("下載官方模型："+dest.name,flush=True)
 with urlopen(url,timeout=45) as r,dest.open('wb') as w:
  n=0
  for b in iter(lambda:r.read(1<<19),b''):
   n+=len(b)
   if n>cap:raise ValueError("模型超過預期大小")
   w.write(b)
 if not matches(dest):raise ValueError("模型內容與驗收版本不符；未安裝")

def main():
 dest=Path('models');dest.mkdir(exist_ok=True)
 needed=('speaker.onnx','asr.onnx','tokens.txt')
 if all(matches(dest/n) for n in needed):
  print("模型已核對，無需再下載。");return
 with tempfile.TemporaryDirectory(dir=dest) as tmp:
  tmp=Path(tmp)
  download(SPEAKER,tmp/'speaker.onnx',35_000_000)
  download(SOURCE,tmp/'asr.tar.bz2',180_000_000)
  names={'model.int8.onnx':('asr.onnx',270_000_000),'tokens.txt':('tokens.txt',500_000)}
  with tarfile.open(tmp/'asr.tar.bz2','r:bz2') as t:
   for m in t:
    k=Path(m.name).name
    if k not in names:continue
    p,limit=names.pop(k)
    if not m.isfile() or m.size>limit:raise ValueError("壓縮檔包含非預期檔案")
    with (tmp/p).open('wb') as out:shutil.copyfileobj(t.extractfile(m),out)
  if not all(matches(tmp/n) for n in needed):raise ValueError("模型內容與驗收版本不符；未安裝")
  for n in needed:(tmp/n).replace(dest/n)
 print("本機聲紋和語音模型已核對。")
if __name__=="__main__": main()

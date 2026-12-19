# -*- coding: utf-8 -*-
"""賈維斯聲紋試驗工具；只輸出比對結果，不提供解鎖權限。"""
import argparse
import getpass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
import unicodedata
import wave
from array import array

DIGITS = "零一二三四五六七八九"
DIGIT_MAP = {a: str(i) for i, a in enumerate(DIGITS)} | {"〇":"0","兩":"2","两":"2","幺":"1"}
LIMIT = 16000 * 10 * 2
AAD = b"JARVIS-VOICE-LAB-v1"
# Illustrative initial value only; not a security-calibrated decision threshold.
EXPERIMENTAL_THRESHOLD = .70


def plain_digits(txt):
    raw = unicodedata.normalize("NFKC", txt)
    raw = re.sub(r"[\s，。,.、：:！!？?；;]+", "", raw)
    out = "".join(DIGIT_MAP.get(c, c) for c in raw)
    return out if re.fullmatch(r"[0-9]{6}", out) else ""


def challenge(now=None):
    return "".join(secrets.choice(DIGITS) for _ in range(6)), (time.monotonic() if now is None else now) + 25


def healthy_pcm(data):
    if not isinstance(data, bytes) or len(data) % 2 or not 16000 * 2 <= len(data) <= LIMIT:
        raise ValueError("語音長度須為 1 至 10 秒（16 kHz、單聲道、16 位元）")
    samples = array("h")
    samples.frombytes(data)
    if os.sys.byteorder != "little":
        samples.byteswap()
    energy = math.sqrt(sum(v*v for v in samples) / len(samples))
    if energy < 45 or sum(abs(v)>32400 for v in samples)/len(samples) > .025:
        raise ValueError("錄音太小聲或明顯失真，請重錄")
    return data


def read_wav(path):
    with wave.open(str(path), "rb") as f:
        if f.getframerate() != 16000 or f.getnchannels() != 1 or f.getsampwidth() != 2:
            raise ValueError("WAV 必須是 16 kHz、單聲道、16 位元 PCM")
        data = f.readframes(LIMIT//2+1)
    return healthy_pcm(data)


def unit(v):
    v = [float(x) for x in v]
    if not 16 <= len(v) <= 2048 or not all(math.isfinite(x) for x in v):
        raise ValueError("無效聲紋向量")
    z = math.sqrt(sum(x*x for x in v))
    if not math.isfinite(z) or z < 1e-10:
        raise ValueError("無效聲紋向量")
    return [x/z for x in v]


def cosine(a, b):
    a, b = unit(a), unit(b)
    if len(a) != len(b):
        raise ValueError("語音模型版本不同，請重新建立樣本")
    return max(-1.0, min(1.0, sum(x*y for x,y in zip(a,b))))


def new_template(engine, recordings):
    if len(recordings) not in range(3,7):
        raise ValueError("請錄同一人的 3～6 段樣本")
    recordings = [healthy_pcm(r) for r in recordings]
    ids = [hashlib.sha256(r).hexdigest() for r in recordings]
    if len(set(ids)) != len(ids):
        raise ValueError("樣本不可直接重複")
    values = [unit(engine.embedding(r)) for r in recordings]
    if not all(len(v)==len(values[0]) for v in values):
        raise ValueError("聲紋向量維度不一致")
    average = unit([sum(x)/len(values) for x in zip(*values)])
    if any(cosine(x, average)<.42 for x in values):
        raise ValueError("錄音品質或說話者差異太大，請重錄")
    return {"model":engine.speaker_sha, "vector":average,"sample_sha256":ids}


class ChallengeCheck:
    def __init__(self, phrase, deadline):
        self.phrase=phrase
        self.deadline=deadline
        self.used=False

    def check(self, engine, template, signal, now=None):
        clock = time.monotonic() if now is None else now
        if self.used or clock >= self.deadline:
            return "挑戰已使用或逾時", None
        self.used=True
        signal=healthy_pcm(signal)
        if template.get("model")!=engine.speaker_sha:
            raise ValueError("聲紋模型已更改，請重新錄入")
        if hashlib.sha256(signal).hexdigest() in template["sample_sha256"]:
            return "與錄入樣本完全重複", None
        spoken=plain_digits(engine.transcript(signal))
        if not spoken or spoken!=plain_digits(self.phrase):
            return "念出的數字與挑戰不符", None
        score=cosine(template["vector"], engine.embedding(signal))
        result="聲紋相似（僅測試）" if score>=EXPERIMENTAL_THRESHOLD else "聲紋差異較大"
        return result,score


def seal(path, data, password):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if len(password)<12:
        raise ValueError("保護聲紋檔的密碼至少 12 個字元")
    salt, nonce=os.urandom(16),os.urandom(12)
    key = Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(password.encode())
    result = b"JVL1"+salt+nonce+AESGCM(key).encrypt(nonce,json.dumps(data,allow_nan=False).encode(),AAD)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".jarvis-voice-",delete=False) as f:
        tmp=Path(f.name)
        f.write(result)
        f.flush()
        os.fsync(f.fileno())
    try:
        # Do not overwrite an existing enrolled template.
        if path.exists():
            raise ValueError("聲紋檔已存在；請先備份或指定新檔名")
        os.link(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def unseal(path, password):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if path.stat().st_size>80_000:
        raise ValueError("不是本工具的聲紋檔")
    content=path.read_bytes()
    if len(content)<49 or not content.startswith(b"JVL1"):
        raise ValueError("不是本工具的聲紋檔")
    salt,nonce=content[4:20],content[20:32]
    key=Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(password.encode())
    obj=json.loads(AESGCM(key).decrypt(nonce,content[32:],AAD))
    if not isinstance(obj,dict) or not re.fullmatch(r"[0-9a-f]{64}",obj.get("model","")):
        raise ValueError("聲紋檔內容不正確")
    unit(obj["vector"])
    if len(obj["sample_sha256"]) not in range(3,7) or any(not re.fullmatch(r"[0-9a-f]{64}",x) for x in obj["sample_sha256"]):
        raise ValueError("聲紋檔內容不正確")
    return obj


class RealEngine:
    def __init__(self, models):
        import sherpa_onnx
        self.np=__import__('numpy')
        from prepare_models import matches
        speaker=models/'speaker.onnx'
        asr=models/'asr.onnx'
        tokens=models/'tokens.txt'
        for f in (speaker,asr,tokens):
            if not f.is_file():
                raise ValueError("缺模型檔："+f.name+"，請看 README")
            if not matches(f):raise ValueError("模型雜湊未通過："+f.name)
        with speaker.open("rb") as f:
            sha=hashlib.sha256()
            while b:=f.read(1024*1024):sha.update(b)
        self.speaker_sha=sha.hexdigest()
        self.enc=sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(speaker),num_threads=2,debug=False,provider="cpu"))
        self.asr=sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(asr),tokens=str(tokens),num_threads=2,debug=False,provider="cpu",language="zh",use_itn=False)
    def samples(self, pcm):
        return self.np.frombuffer(pcm,dtype='<i2').astype(self.np.float32)/32768
    def embedding(self,pcm):
        stream=self.enc.create_stream()
        stream.accept_waveform(16000,self.samples(pcm))
        stream.input_finished()
        if not self.enc.is_ready(stream):
            raise ValueError("聲紋錄音不足")
        return self.enc.compute(stream)
    def transcript(self,pcm):
        stream=self.asr.create_stream()
        stream.accept_waveform(16000,self.samples(pcm))
        self.asr.decode_stream(stream)
        return stream.result.text


def microphone_pcm(seconds):
    try:
        import sounddevice as sd
        recording=sd.rec(seconds*16000,samplerate=16000,channels=1,dtype="int16",blocking=True)
        return healthy_pcm(recording.astype("<i2",copy=False).tobytes())
    except (ImportError, OSError) as e:
        raise ValueError("讀不到本機麥克風。請確認驅動、權限和聲音套件。") from e
    except Exception as e:
        raise ValueError("錄音未完成或收音不清楚。請確認麥克風權限、音量，並能錄製單聲道 16 kHz。") from e


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models",type=Path,default=Path("models"))
    ap.add_argument("--template",type=Path,default=Path(".owner.voice"))
    sp=ap.add_subparsers(dest="mode",required=True)
    e=sp.add_parser("enroll")
    e.add_argument("wav",nargs="*",type=Path)
    sp.add_parser("challenge")
    a=ap.parse_args()
    try:
        engine=RealEngine(a.models)
        if a.mode=="enroll":
            if a.template.exists():
                raise ValueError("已有聲紋檔，未覆寫")
            p=getpass.getpass("為本機聲紋檔設定密碼：")
            if p!=getpass.getpass("再輸入一次："):
                raise ValueError("密碼不一致")
            if a.wav:
                recs=[read_wav(w) for w in a.wav]
            else:
                recs=[]
                for sentence in ("嘿賈維斯，請幫我打開今天的行程", "現在測試我的聲音，不需要連接網路", "今天想整理待辦和旅行計畫"):
                    input("準備好後按 Enter，再念：「"+sentence+"」")
                    print("錄音 5 秒…",flush=True)
                    recs.append(microphone_pcm(5))
            seal(a.template,new_template(engine,recs),p)
            print("已建立加密本機聲紋；原 WAV 不會由本工具複製。仍未啟用登入。")
        else:
            p=getpass.getpass("輸入本機聲紋檔密碼：")
            try:
                template=unseal(a.template,p)
            except Exception:
                raise ValueError("密碼錯誤或聲紋檔無法讀取") from None
            print("按下 Enter 後才會開啟麥克風，錄音 5 秒；原音不存檔。")
            input()
            phrase,deadline=challenge()
            print("請自然念出這六個數字："+ " ".join(phrase),flush=True)
            raw=microphone_pcm(5)
            result,score=ChallengeCheck(phrase,deadline).check(engine,template,raw)
            print(result if score is None else result+"｜分數："+str(round(score,3)))
            print("此為本機試驗，不會開通任何帳戶、付款或賈維斯功能。")
    except (ValueError,OSError,ImportError) as ex:
        ap.exit(1,str(ex)+"\n")


if __name__=="__main__":
    main()

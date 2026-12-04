#!/usr/bin/env python3
"""끝맺지 못한 녹화(raw.mp4 — moov 없음: 녹화 중 VM 이 꺼졌다)를 되살린다.

    python3 recover_mp4.py <깨진 raw.mp4> <같은 설정으로 찍은 멀쩡한 mp4> <나올 mp4>

ffmpeg(libx264)의 mp4 는 mdat 안에 길이(4바이트)+NAL 이 이어지고, SPS·PPS 는 끝에 쓰는 moov(avcC)에만 있다.
같은 설정으로 찍은 파일의 avcC 에서 SPS·PPS 를 빌려 Annex B 스트림으로 풀고 30fps 로 다시 담는다(x11grab 은 고정 30fps).
"""
import struct
import subprocess
import sys

broken, ref, out = sys.argv[1:4]


def avcc(path):
    data = open(path, "rb").read()
    i = data.find(b"avcC")
    b = data[i + 4:]
    n_sps = b[5] & 0x1F
    p, sps, pps = 6, [], []
    for _ in range(n_sps):
        ln = struct.unpack(">H", b[p:p + 2])[0]; sps.append(b[p + 2:p + 2 + ln]); p += 2 + ln
    n_pps = b[p]; p += 1
    for _ in range(n_pps):
        ln = struct.unpack(">H", b[p:p + 2])[0]; pps.append(b[p + 2:p + 2 + ln]); p += 2 + ln
    return sps, pps


sps, pps = avcc(ref)
f = open(broken, "rb")
head = f.read(4096)
m = head.find(b"mdat")
pos = m + 4
if struct.unpack(">I", head[m - 4:m])[0] == 1:
    pos += 8  # 64-bit size
f.seek(0, 2); size = f.tell(); f.seek(pos)
h264 = out + ".h264"
frames = 0
with open(h264, "wb") as o:
    for x in sps + pps:
        o.write(b"\x00\x00\x00\x01" + x)
    while pos + 4 <= size:
        ln = struct.unpack(">I", f.read(4))[0]
        if ln == 0 or pos + 4 + ln > size:
            break
        nal = f.read(ln)
        t = nal[0] & 0x1F
        if t not in (1, 5, 6, 7, 8, 9):
            break  # 깨진 꼬리
        if t in (1, 5):
            frames += 1
        o.write(b"\x00\x00\x00\x01" + nal)
        pos += 4 + ln
print(f"frames {frames} ({frames / 30:.1f}s), read {pos}/{size} bytes")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-r", "30", "-i", h264, "-c", "copy", "-movflags", "+faststart", out], check=True)

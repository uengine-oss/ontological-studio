#!/usr/bin/env python3
"""1장 녹화 — 이 교재의 실행(Docker 없이)을 내렸다 다시 띄우고 포트를 확인하는 터미널. PostgreSQL 은 내리지 않는다(keep-pg).
    python3 rec_setup.py   → capture/term/setup-*.png
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from term import Term  # noqa: E402

t = Term("setup", title="~/ax-school/nvidia-auto-ontology  —  Docker 없이 실행", cwd=HERE)
t.type("clear"); t.enter(); time.sleep(0.5)
t.type("bash run/stop-course.sh keep-pg"); t.enter(); time.sleep(0.8); t.wait(r"^\$\s*$", 60); time.sleep(1)
t.snap("setup-01-stopped")
t.type("bash run/start-course.sh"); t.enter(); time.sleep(1)
t.wait(r"^웹 http", 300); time.sleep(1); t.snap("setup-02-started")
t.type('for p in 3100 3101 3102 3103; do printf "%s " $p; lsof -nP -iTCP:$p -sTCP:LISTEN -Fn | grep "^n" | head -1; done'); t.enter()
time.sleep(3); t.snap("setup-03-ports")
t.close()
print("done")

# -*- coding: utf-8 -*-
"""
Azadi Vip — لودر
════════════════════════════════════════════════════════════════════
اجرا:   python 00-run.py
فایل‌های NN-*.py به ترتیب شماره در «یک فضای نام مشترک» بارگذاری می‌شوند
(مثل یک فایل واحد، ولی تقسیم‌شده). نام‌گذاری با عدد/خط‌تیره import عادی را
غیرممکن می‌کند، برای همین این لودر وجود دارد.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NS = {"__name__": "goldpass", "__file__": os.path.join(HERE, "99-main.py")}


def load_all(ns=None):
    ns = NS if ns is None else ns
    files = sorted(
        f for f in os.listdir(HERE)
        if re.match(r"^\d\d-.+\.py$", f) and not f.startswith("00-")
    )
    for fname in files:
        path = os.path.join(HERE, fname)
        with open(path, "r", encoding="utf-8") as fh:
            src = fh.read()
        exec(compile(src, path, "exec"), ns)
    return files


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    load_all()
    NS["main"]()

import argparse
import json
import os
import re

import joblib
import numpy as np
import pandas as pd

# Data preprocessing

Noise_lists = [
    "scroll to continue", "advertisement", "baca juga", "bagikan", "salin pranala",
    "copyright", "©", "all rights reserved", "dilarang keras", "crawling", "izin tertulis",
    "whatsapp", "foto:", "sumber:", "read also", "also read", "http", "www.", "- detik",
    "lihat juga", "please update your browser", "mau notif", "ikuti saluran", "anda menyukai artikel",
]

URL_RE = re.compile(r"https?://\S+|www\.\S+")
PSN_RE = re.compile(
    r"\bPSN\b|Pasifik Satelit|Satelit Nusantara|Nusantara\s+(Satu|Dua|Tiga|Lima|One|Two|Three|Five)",
    flags=re.IGNORECASE
)
ID_WORDS = re.compile(r"\b(yang|dan|di|untuk|dengan|dari|pada|ini|itu|dalam|akan)\b", re.IGNORECASE)
EN_WORDS = re.compile(r"\b(the|and|of|to|in|for|with|that|is|are)\b", re.IGNORECASE)

def clean_article(text):
    lines = []
    for line in str(text).replace("\xa0", "").split("\n"):
        line = line.strip()
        if not line or any(w in line.lower() for w in Noise_lists):
            continue
        line = URL_RE.sub("", line)
        line = line.replace("[_]", "").replace("[...]", "")
        line = re.sub(n"\s+", " ", line).strip()
        if line:
            lines.append(line)
    return " ".join(lines)

def strip_source(title, source=""):
    title = str(title).strip()
    base = lambda x: re.sub(r"\.(com|co\.id|id|net|org)$", "", x.strip().lower())
    src = base(str(source))
    

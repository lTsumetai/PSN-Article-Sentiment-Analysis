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
    while True:
        m = re.search(r"\s+-\s+([^-]+)$", title)
        if not m:
            break
        suffix = base(m.group(1))
        if suffix == src or (len(suffix) > 3 and src and (suffix in src or src in suffix)):
            title = title[:m.start()]. strip()
        else:
            break
    return title

def count_psn_sentences(text):
    sentences = {s.strip() for s in re.split(r"(?<=[.!?])\s+", text)}
    return sum(bool(PSN_RE.search(s)) for s in sentences)

def detect_lang(text):
    sample = text[:3000]
    return "en" if len(EN_WORDS.findall(sample)) > len(ID_WORDS.findall(sample)) else "id"


# prediction object for predicting

class PSNPredictor:
    def __init__(self, artifacts_dir="model_artifacts", embedder=None):
        from bertopic import BERTopic

        with open(os.path.join(artifacts_dir, "meta.json"), encoding="utf-8") as f:
            self.meta = json.load(f)

        self.topic_model = BERTopic.load(os.path.join(artifacts_dir, "bertopic_model"))
        self.sentiment_model = joblib.load(os.path.join(artifacts_dir, "sentiment_pipeline.joblib"))

        if embedder is None:
            from sentence_transformers import SentenceTransformer
            embedder = SentenceTransformer(self.meta["embedding_model"])
        self.embedder = embedder

        self.topic_labels = {int(k): v for k, v in self.meta["topic_labels"].items()}
        self.group_of_topic = {int(k): v for k, v in self.meta["group_of_topic"].items()}
        self.outlier_threshold = self.meta["outlier_threshold"]
        self.doc_chars = self.meta["doc_chars"]
        self.min_chars = self.meta["min_chars"]
        self.min_sentences = self.meta["min_sentences"]

    


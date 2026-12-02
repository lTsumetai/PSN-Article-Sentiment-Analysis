import argparse
import json
import os
import re

import joblib
import numpy as np
import pandas as pd


NOISE_LISTS = [
    "scroll to continue", "advertisement", "baca juga", "bagikan", "salin pranala",
    "copyright", "©", "all rights reserved", "dilarang keras", "crawling", "izin tertulis",
    "whatsapp", "foto:", "sumber:", "read also", "also read", "http", "www.", "- detik",
    "lihat juga", "please update your browser", "mau notif", "ikuti saluran", "anda menyukai artikel",
]
URL_RE = re.compile(r"https?://\S+|www\.\S+")
PSN_RE = re.compile(
    r"\bPSN\b|Pasifik Satelit|Satelit Nusantara|Nusantara\s+(Satu|Dua|Tiga|Lima|One|Two|Three|Five)",
    flags=re.IGNORECASE,
)
ID_WORDS = re.compile(r"\b(yang|dan|di|untuk|dengan|dari|pada|ini|itu|dalam|akan)\b", re.IGNORECASE)
EN_WORDS = re.compile(r"\b(the|and|of|to|in|for|with|that|is|are)\b", re.IGNORECASE)


def clean_article(text):
    lines = []
    for line in str(text).replace("\xa0", " ").split("\n"):
        line = line.strip()
        if not line or any(w in line.lower() for w in NOISE_LISTS):
            continue
        line = URL_RE.sub("", line)
        line = line.replace("[…]", "").replace("[...]", "")
        line = re.sub(r"\s+", " ", line).strip()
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
            title = title[:m.start()].strip()
        else:
            break
    return title


def count_psn_sentences(text):
    sentences = {s.strip() for s in re.split(r"(?<=[.!?])\s+", text)}
    return sum(bool(PSN_RE.search(s)) for s in sentences)


def detect_lang(text):
    sample = text[:3000]
    return "en" if len(EN_WORDS.findall(sample)) > len(ID_WORDS.findall(sample)) else "id"



class PSNPredictor:
    def __init__(self, artifacts_dir="model_artifacts", embedder=None):
        """
        artifacts_dir : folder created by the export cell in the notebook.
        embedder      : optional object with .encode(list_of_str) -> np.ndarray.
                        If None, the SentenceTransformer named in meta.json is loaded.
        """
        from bertopic import BERTopic  # imported here so the sentiment part has no hard dependency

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

    def _prepare(self, df):
        out = pd.DataFrame(index=df.index)
        source = df["source"] if "source" in df else pd.Series("", index=df.index)
        out["title_clean"] = [strip_source(t, s) for t, s in zip(df["title"], source)]
        out["text"] = df["article_text"].apply(clean_article)
        out["n_chars"] = out["text"].str.len()
        out["lang"] = out["text"].apply(detect_lang)
        out["psn_sentences"] = out["text"].apply(count_psn_sentences)
        out["psn_in_title"] = out["title_clean"].apply(lambda t: bool(PSN_RE.search(t)))
        # same keep-rule as the notebook (section 3), reported as a flag instead of dropping rows
        out["psn_relevant"] = out["psn_in_title"] | (out["psn_sentences"] >= self.min_sentences)
        out["too_short"] = out["n_chars"] < self.min_chars
        return out

    def _topics(self, docs):
        embeddings = np.asarray(self.embedder.encode(docs, show_progress_bar=False, batch_size=32))
        topics, _ = self.topic_model.transform(docs, embeddings)
        topics = list(topics)
        if -1 in topics:
            # Same rule as BERTopic.reduce_outliers(strategy="embeddings", threshold=0.7) in the notebook:
            # an outlier joins the most similar topic only if cosine similarity >= threshold.
            # Written out here because reduce_outliers raises an error when the saved model has no -1 topic.
            from sklearn.metrics.pairwise import cosine_similarity
            tm = self.topic_model
            topic_emb = np.asarray(tm.topic_embeddings_)[tm._outliers:]
            topic_ids = sorted(t for t in tm.get_topics() if t != -1)
            ids = [i for i, t in enumerate(topics) if t == -1]
            sim = cosine_similarity(embeddings[ids], topic_emb)
            sim[sim < self.outlier_threshold] = 0
            for i, row in zip(ids, sim):
                if row.sum() > 0:
                    topics[i] = topic_ids[int(np.argmax(row))]
        return list(topics)

    def _sentiment(self, texts):
        proba = self.sentiment_model.predict_proba(texts)
        classes = list(self.sentiment_model.classes_)
        p = pd.DataFrame(proba, columns=["p_" + c for c in classes])
        label = np.array(classes)[proba.argmax(axis=1)]
        return p, label

    def predict(self, articles):
        """
        articles : DataFrame with columns 'title' and 'article_text' ('source' is optional),
                   or a list of dicts with the same keys.
        returns  : DataFrame with one row per article.
        """
        df = pd.DataFrame(articles).reset_index(drop=True)
        missing = {"title", "article_text"} - set(df.columns)
        if missing:
            raise ValueError(f"missing column(s): {sorted(missing)}")

        prep = self._prepare(df)

        # topic input = title + first 1500 chars (notebook, section 6)
        docs = (prep["title_clean"] + ". " + prep["text"].str.slice(0, self.doc_chars)).tolist()
        # sentiment input = title + full text (notebook, section 9)
        sent_texts = (prep["title_clean"] + ". " + prep["text"]).tolist()

        topics = self._topics(docs)
        p, label = self._sentiment(sent_texts)

        res = prep[["title_clean", "lang", "n_chars", "psn_sentences", "psn_relevant", "too_short"]].copy()
        res["topic"] = topics
        res["topic_label"] = [self.topic_labels.get(t, "Unnamed topic") for t in topics]
        res["group"] = [self.group_of_topic.get(t) for t in topics]
        for c in ["p_negative", "p_neutral", "p_positive"]:
            res[c] = p[c].values
        res["sentiment"] = label
        res["sentiment_score"] = res["p_positive"] - res["p_negative"]
        return res

    def predict_one(self, title, article_text, source=""):
        row = self.predict([{"title": title, "article_text": article_text, "source": source}]).iloc[0]
        return row.to_dict()



def main():
    ap = argparse.ArgumentParser(description="Predict topic and sentiment for PSN news articles")
    ap.add_argument("--input", required=True, help="CSV with columns title, article_text (and optional source)")
    ap.add_argument("--output", default="predictions.csv")
    ap.add_argument("--artifacts", default="model_artifacts")
    args = ap.parse_args()

    df = pd.read_csv(args.input)
    result = PSNPredictor(args.artifacts).predict(df)
    out = pd.concat([df.reset_index(drop=True), result.add_prefix("pred_")], axis=1)
    out.to_csv(args.output, index=False)
    print(f"Saved {len(out)} predictions to {args.output}")


if __name__ == "__main__":
    main()

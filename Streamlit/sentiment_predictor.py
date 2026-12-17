import json
from pathlib import Path

import joblib
import pandas as pd
import plotly.express as px
import streamlit as st

from common import SENTIMENT_COLORS, SENTIMENT_ORDER
from psn_inference import PSN_RE, clean_article, count_psn_sentences, detect_lang, strip_source

ARTIFACTS = Path(__file__).resolve().parent.parent / "model_artifacts"

@st.cache_resource
def load_model():
    model = joblib.load(ARTIFACTS / "sentiment_pipeline.joblib")
    meta_path = ARTIFACTS / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    return model, meta

def predict(model, title, text, source):
    title_clean = strip_source(title, source)
    text_clean = clean_article(text)
    model_input = f"{title_clean}. {text_clean}"
    proba = model.predict_proba([model_input])[0]
    probs = dict(zip(model.classes_, proba))
    label = max(probs, key=probs.get)
    return label, probs, title_clean, text_clean

st.title("Sentiment predictor")
st.caption("enter or pastea news article about psn and the classifier will predict its sentiment")

if not (ARTIFACTS / "sentiment_pipeline.joblib").exists():
    st.error("Model file not found: `model_artifacts/sentiment_pipeline.joblib`.")
    st.markdown("Run the export cell at the end of the notebook, then put the `model_artifacts` folder "
                "next to `app.py` (same level as `common.py`).")
    st.stop()

model, meta = load_model()

# User input
with st.form("article_form"):
    title = st.text_input("Article title")
    source = st.text_input("Publisher(optional)", placeholder="e.g detiknet",
                            help="Only used to remove the publisher name from the end of the title.")
    text = st.text_area("Article text", height=300, placeholder="Enter or paste the full article here")
    submitted = st.form_submit_button("Predict sentiment", type="primary")

if not submitted:
    st.stop()

if not title.strip() or not text.strip():
    st.warning("Please fill in both the title and the article text.")
    st.stop()

label, probs, title_clean, text_clean = predict(model, title, text, source)

# Prediction Result
st.divider()
st.subheader("Result")

score = probs.get("positive", 0) - probs.get("negative", 0)
c1, c2, c3 = st.columns(3)
c1.metric("Predicted Sentiment", label.capitalize())
c2.metric("confidence", f"{probs[label] * 100:.0f}%")
c3.metric("Sentiment score", f"{score:+.2f}", help="positive probability minus negative probability (-1 to +1)")

prob_df = pd.DataFrame({"sentiment": list(probs.keys()), "probability": [p* 100 for p in probs.values()]})
prob_df["sentiment"] = pd.Categorical(prob_df["sentiment"], categories=SENTIMENT_ORDER, ordered=True)
prob_df = prob_df.sort_values("sentiment")
fig = px.bar(prob_df, x="probability", y="sentiment", orientation="h", color="sentiment",
             color_discrete_map=SENTIMENT_COLORS, text=prob_df["probability"].map("{:.0f}%".format))
fig.update_layout(showlegend=False, xaxis_title="Probability (%)", yaxis_title="",
                  xaxis_range=[0, 100], height=250, margin=dict(t=10))
st.plotly_chart(fig, width="stretch")

# Warnings
notes = []
min_chars = meta.get("min_chars")
min_sentences = meta.get("min_sentences")
if min_chars and len(text_clean) < min_chars:
    notes.append(f"The cleaned text is short ({len(text_clean)} characters). "
                 "Short articles give less reliable predictions.")
if min_sentences:
    psn_in_title = bool(PSN_RE.search(title_clean))
    if not (psn_in_title or count_psn_sentences(text_clean) >= min_sentences):
        notes.append("This article does not seem to be about PSN. The model was only trained on PSN news.")
if detect_lang(text_clean) == "en":
    notes.append("The article looks English. Most of the training articles are Indonesian.")

for note in notes:
    st.warning(note)

st.caption("The model was trained on a limited set of hand-labelled articles, so treat the result as a "
           "guide, not a fact.")

with st.expander("What the model actually read"):
    st.write(f"**Title:** {title_clean}")
    st.write(text_clean)
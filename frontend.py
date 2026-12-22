import os

import requests
import streamlit as st


API = os.getenv("GS_API_URL", "http://127.0.0.1:8000")
st.set_page_config(page_title="GraphScholar", page_icon="📚", layout="centered")


def api(method: str, path: str, **kwargs):
    try:
        response = requests.request(method, API + path, timeout=(5, 180), **kwargs)
        if not response.ok:
            detail = response.json().get("detail")
            st.error(detail if isinstance(detail, str) else "Check the supplied fields.")
            st.stop()
        return response.json()
    except requests.RequestException:
        st.error("Cannot reach the research API. Check the server before retrying.")
        st.stop()


with st.sidebar:
    st.header("Paper library")
    with st.expander("Upload a PDF"):
        with st.form("upload", clear_on_submit=False):
            file = st.file_uploader("PDF", type="pdf")
            title = st.text_input("Paper title", max_chars=255)
            year = st.number_input("Publication year", 1, 2100, 2024)
            if st.form_submit_button("Save paper"):
                if file and title.strip():
                    saved = api("POST", "/papers/upload", files={"file": (file.name, file.getvalue())},
                                data={"title": title, "year": year})
                    st.session_state["selected"] = saved["id"]
                    st.success(f"Saved {saved['chunk_count']} chunks. Index this paper below.")
                else:
                    st.warning("Choose a PDF and enter a title.")
    library = {row["id"]: row for row in api("GET", "/papers")}
    if library:
        selected = st.selectbox("Paper to index", list(library), key="selected",
                                format_func=lambda key: f"{key} · {library[key]['title']}")
        if st.button("Index paper", use_container_width=True):
            with st.spinner("Indexing passages and graph evidence…"):
                result = api("POST", f"/papers/{selected}/index")
            st.success(f"{result['chunks']} chunks indexed · {result['embedded']} new embeddings")
    else:
        st.info("Upload a PDF to start your library.")

st.title("GraphScholar")
st.caption("Search indexed papers and inspect the passages behind each answer.")
with st.form("research"):
    question = st.text_area("Research question", placeholder="How did participants use mobile devices?", max_chars=500)
    left, right = st.columns([2, 1])
    mode = left.selectbox("Retrieval", ["graph", "hybrid", "vector"],
                          format_func={"graph": "Graph + hybrid", "hybrid": "Vector + keywords", "vector": "Vector only"}.get)
    limit = right.slider("Passages", 1, 10, 5)
    ask = st.form_submit_button("Ask with citations", type="primary")
    search = st.form_submit_button("Search passages")

if ask or search:
    if len(question.strip()) < 2:
        st.warning("Enter a question first.")
        st.stop()
    with st.spinner("Reviewing evidence…"):
        response = api("POST", "/ask" if ask else "/search",
                       json={"question": question, "mode": mode, "limit": limit})
    if ask:
        st.subheader("Answer")
        st.text(response["answer"])
        passages = response["passages"]
        citations = response["citations"]
    else:
        passages, citations = response, []
    if not passages:
        st.info("No matching passages. Check that your PDFs have been indexed.")
    for item in passages:
        cited = item["chunk_id"] in citations
        label = f"PDF page {item['page_number']} · Chunk {item['chunk_id']}"
        with st.expander(("Cited · " if cited else "") + label, expanded=cited):
            st.text(item["title"])
            st.caption(f"Paper {item['paper_id']} · Page chunk index {item['chunk_index']}")
            st.text(item["content"])

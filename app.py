import time

import streamlit as st

from chatbot import new_state, new_user_profile, process_message


st.set_page_config(
    page_title="Saathi | TNEA Counselling Companion",
    page_icon="🎓",
    layout="centered",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Playfair+Display:wght@600;700&display=swap');
        :root { --ink:#0d1210; --surface:#151c19; --line:rgba(229,239,230,.11); --muted:#a7b2ab; --sage:#b8efb4; }
        #MainMenu, footer, [data-testid="stHeader"], [data-testid="stToolbar"] { display:none !important; }
        .stApp, [data-testid="stAppViewContainer"] {
            background:radial-gradient(ellipse 56% 34% at 50% 44%,rgba(68,111,78,.18),transparent 72%),radial-gradient(ellipse 35% 25% at 12% 5%,rgba(117,165,116,.08),transparent 80%),var(--ink) !important;
            color:#f5f8f5; font-family:'DM Sans',sans-serif;
        }
        [data-testid="stMainBlockContainer"] { max-width:850px !important; padding:0 1.5rem 7.5rem !important; }
        [data-testid="stBottom"] > div { background:linear-gradient(transparent,var(--ink) 28%) !important; padding:2.25rem 1.5rem 1.2rem !important; }
        [data-testid="stChatInput"] {
            max-width:720px; margin:0 auto; background:rgba(30,40,36,.96) !important; border:1px solid var(--line) !important;
            border-radius:18px !important; padding:.35rem .65rem .35rem 1.1rem !important; box-shadow:0 12px 36px rgba(0,0,0,.32) !important;
        }
        [data-testid="stChatInput"]:focus-within { border-color:rgba(184,239,180,.45) !important; box-shadow:0 0 0 3px rgba(184,239,180,.08),0 12px 36px rgba(0,0,0,.32) !important; }
        [data-testid="stChatInput"] textarea { color:#f5f8f5 !important; caret-color:var(--sage) !important; font-family:'DM Sans',sans-serif !important; font-size:.98rem !important; }
        [data-testid="stChatInput"] textarea::placeholder { color:#a7b2ab !important; }
        [data-testid="stChatInputSubmitButton"] { background:var(--sage) !important; border-radius:11px !important; height:34px !important; width:34px !important; padding:7px !important; }
        [data-testid="stChatInputSubmitButton"] svg { fill:#123117 !important; }
        [data-testid="stChatInputSubmitButton"]:disabled { opacity:.32 !important; }
        [data-testid="stChatMessage"] { background:transparent !important; border:0 !important; padding:.8rem 0 !important; }
        [data-testid="stChatMessageContent"] { color:#eaf0eb !important; font-family:'DM Sans',sans-serif !important; line-height:1.65; }
        [data-testid="stChatMessageAvatarUser"] { background:#31463a !important; }
        .stMarkdown p, .stMarkdown li { color:#eaf0eb !important; line-height:1.65; }
        .stMarkdown table { border-collapse:collapse; width:100%; }
        .stMarkdown th { color:var(--sage) !important; border-bottom:1px solid var(--line) !important; padding:.65rem; text-align:left; }
        .stMarkdown td { border-bottom:1px solid rgba(229,239,230,.07) !important; padding:.65rem; }
        .stMarkdown code { color:#d8f5d5 !important; background:rgba(184,239,180,.12) !important; border:1px solid rgba(184,239,180,.18) !important; border-radius:5px; padding:.12rem .35rem; }
        .saathi-welcome { min-height:76vh; display:flex; align-items:center; justify-content:center; text-align:center; }
        .saathi-brand { margin-bottom:1.1rem; }
        .saathi-mark { width:47px; height:47px; margin:0 auto .9rem; display:grid; place-items:center; background:linear-gradient(145deg,#c8f7c3,#80bf83); color:#16351a; border-radius:15px; font-size:1.4rem; box-shadow:0 8px 28px rgba(117,200,120,.18); }
        .saathi-name { color:var(--sage); font-size:.78rem; font-weight:700; letter-spacing:.19em; text-transform:uppercase; }
        .saathi-welcome h1 { color:#f7faf7; font-family:'Playfair Display',Georgia,serif; font-size:clamp(2.35rem,6vw,4rem); line-height:1.1; margin:0 0 .9rem; letter-spacing:-.04em; }
        .saathi-welcome p { color:var(--muted) !important; max-width:570px; margin:0 auto; font-size:1rem; }
        .saathi-pills { display:flex; justify-content:center; gap:.45rem; flex-wrap:wrap; margin-top:1.8rem; }
        .saathi-pill { color:#c8d4ca; background:rgba(255,255,255,.045); border:1px solid var(--line); border-radius:999px; padding:.43rem .75rem; font-size:.8rem; }
        @media (max-width:600px) { [data-testid="stMainBlockContainer"] { padding-left:1rem !important; padding-right:1rem !important; } [data-testid="stBottom"] > div { padding-left:1rem !important; padding-right:1rem !important; } .saathi-welcome { min-height:70vh; } }
    </style>
    """,
    unsafe_allow_html=True,
)

if "messages" not in st.session_state:
    st.session_state.messages = []
if "chatbot_state" not in st.session_state:
    st.session_state.chatbot_state = new_state()
if "user_profile" not in st.session_state:
    st.session_state.user_profile = new_user_profile()

# Sync user_profile with Python chatbot_state
st.session_state.user_profile["maths"] = st.session_state.chatbot_state.get("maths")
st.session_state.user_profile["physics"] = st.session_state.chatbot_state.get("physics")
st.session_state.user_profile["chemistry"] = st.session_state.chatbot_state.get("chemistry")
st.session_state.user_profile["cutoff"] = st.session_state.chatbot_state.get("cutoff")

prompt = st.chat_input("Ask Saathi anything about TNEA")

if not st.session_state.messages and not prompt:
    st.markdown(
        """
        <section class="saathi-welcome"><div>
          <div class="saathi-brand"><div class="saathi-mark">✦</div><div class="saathi-name">Saathi</div></div>
          <h1>Your TNEA journey,<br>with a saathi.</h1>
          <p>Share your cutoff, community, preferred branch, or district. I’ll help you discover college options with clarity.</p>
          <div class="saathi-pills"><span class="saathi-pill">Cutoff guidance</span><span class="saathi-pill">College matches</span><span class="saathi-pill">Branch insights</span></div>
        </div></section>
        """,
        unsafe_allow_html=True,
    )

for message in st.session_state.messages:
    avatar = "✨" if message["role"] == "assistant" else "👤"
    with st.chat_message(message["role"], avatar=avatar):
        st.markdown(message["content"])

if prompt:
    with st.chat_message("user", avatar="👤"):
        st.markdown(prompt)
    with st.chat_message("assistant", avatar="✨"):
        message_placeholder = st.empty()
        full_response = ""
        try:
            raw_response, updated_history = process_message(
                user_message=prompt,
                state=st.session_state.chatbot_state,
                chat_history=st.session_state.messages,
            )
            st.session_state.messages = updated_history
        except Exception as exc:
            raw_response = f"I had trouble reaching the TNEA data service: {exc}"
            st.session_state.messages.extend([{"role":"user","content":prompt}, {"role":"assistant","content":raw_response}])
        for chunk in raw_response.split(" "):
            full_response += chunk + " "
            time.sleep(0.015)
            message_placeholder.markdown(full_response + "▍")
        message_placeholder.markdown(full_response)
        
        if st.session_state.chatbot_state.get("_debug_info"):
            dbg = st.session_state.chatbot_state["_debug_info"]
            with st.expander("Developer Debug", expanded=False):
                st.write("User Question:", dbg.get("User Question"))
                st.write("Intent:", dbg.get("Intent"))
                st.write("District:", dbg.get("District"))
                st.write("Districts:", dbg.get("Districts"))
                st.write("College:", dbg.get("College"))
                st.write("College Code:", dbg.get("College Code"))
                st.write("Branch:", dbg.get("Branch"))
                st.write("Branches:", dbg.get("Branches"))
                st.write("Cutoff:", dbg.get("Cutoff"))
                st.write("Category:", dbg.get("Category"))
                st.write("Active Filters:", dbg.get("Active Filters"))
                st.write("Result Count:", dbg.get("Result Count"))

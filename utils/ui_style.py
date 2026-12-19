import base64
import html
from pathlib import Path

import streamlit as st


_MIME = {".mp4": "video/mp4", ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg"}


@st.cache_data(show_spinner=False)
def _data_uri(path: str):
    """Return a data: URI for a bundled asset, or None when the file is absent."""
    p = Path(path)
    if not p.exists():
        return None
    mime = _MIME.get(p.suffix.lower())
    if not mime:
        return None
    return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode("utf-8")


def render_dynamic_logo(video_path: str, max_width: str = "560px", loop: bool = True,
                        still_path: str | None = None) -> bool:
    """
    Render a muted, chrome-free logo animation centered in a soft rounded card.
    Returns False (renders nothing) if the file is missing, so callers can fall
    back to a static logo.

    A visitor who asks the system for reduced motion sees ``still_path`` instead,
    which should be the frame the animation ends on. The swap is CSS-only,
    because Streamlit strips scripts from page markup, so both files reach the
    browser and only one of them is displayed: keep the still small.
    """
    video = _data_uri(video_path)
    if not video:
        return False
    still = _data_uri(still_path) if still_path else None
    loop_attr = "loop " if loop else ""
    still_html = (
        f'<img class="logo-still" alt="A₂A-iCAP logo" src="{still}">' if still else ""
    )
    st.markdown(
        f"""
        <div class="logo-card{' has-still' if still else ''}" style="max-width:{max_width};">
          <video class="logo-video" aria-label="A₂A-iCAP logo animation" autoplay muted {loop_attr}playsinline>
            <source src="{video}" type="video/mp4">
          </video>
          {still_html}
        </div>
        """,
        unsafe_allow_html=True,
    )
    return True


_BADGE_TONES = {
    "good":    ("#D1FAE5", "#065F46", "#6EE7B7"),
    "warn":    ("#FEF3C7", "#92400E", "#FCD34D"),
    "bad":     ("#FEE2E2", "#991B1B", "#FCA5A5"),
    "info":    ("#DBEAFE", "#1E40AF", "#93C5FD"),
    "neutral": ("#F3F4F6", "#1F2937", "#CBD5E1"),
}


def status_badge(label: str, value, tone: str = "neutral", help_text: str = "") -> str:
    """
    Build one wrap-safe "label + colored pill" card as an HTML string, meant
    to replace st.metric() for short categorical results (e.g. "Predicted
    Active", "Inside AD", "Tier 1"). Unlike st.metric, the value text wraps
    instead of being clipped when it doesn't fit the column width.
    Combine several with render_badge_row().
    """
    bg, fg, border = _BADGE_TONES.get(tone, _BADGE_TONES["neutral"])
    value_str = html.escape("N/A" if value is None else str(value))
    label_str = html.escape(str(label))
    help_html = (
        f'<div style="font-size:0.79rem;color:#4B5563;margin-top:6px;line-height:1.4;">{html.escape(help_text)}</div>'
        if help_text else ""
    )
    # Built as one unbroken line (no embedded newlines/blank lines): when several of these
    # are joined together into a single st.markdown() call, a stray blank line in the middle
    # makes the markdown parser treat it as plain text instead of HTML past that point.
    return (
        '<div style="background:#FFFFFF;border:1px solid #E5E7EB;border-radius:12px;padding:10px 14px;height:100%;">'
        f'<div style="font-size:0.8rem;color:#4B5563;margin-bottom:6px;font-weight:600;">{label_str}</div>'
        f'<span style="display:inline-block;background:{bg};color:{fg};border:1.5px solid {border};'
        'padding:3px 12px;border-radius:20px;font-weight:700;font-size:0.92rem;'
        f'white-space:normal;word-break:break-word;line-height:1.3;">{value_str}</span>'
        f'{help_html}'
        '</div>'
    )


def _card_grid(cards: list) -> None:
    """One row of cards, its column count fixed by how many there are."""
    if not cards:
        return
    st.markdown(f'<div class="card-grid cols-{min(len(cards), 4)}">' + "".join(cards) + "</div>",
                unsafe_allow_html=True)


def render_badge_row(badges: list) -> None:
    """Render status_badge() cards in one row that stacks on a phone instead of clipping."""
    _card_grid(badges)


def summary_tiles(tiles: list) -> None:
    """
    Render the "how many candidates reached this state" counts for a step.

    Same row as render_badge_row(), so a step's counts and its per-candidate
    badges share one grid, and the counts stay side by side above the table they
    describe instead of becoming full-height blocks that push it off the screen.
    Each tile is (label, value) or (label, value, qualifier).
    """
    cards = []
    for tile in tiles:
        label, value = tile[0], tile[1]
        note = tile[2] if len(tile) > 2 else ""
        cards.append(
            '<div class="tile">'
            f'<span class="tile-label">{html.escape(str(label))}</span>'
            f'<span class="tile-value">{html.escape(str(value))}</span>'
            + (f'<span class="tile-note">{html.escape(str(note))}</span>' if note else "")
            + '</div>'
        )
    _card_grid(cards)


GLOSSARY = {
    "SMILES": "A text code used by software to store a molecule's chemical structure.",
    "CAS No.": "A unique ID number officially assigned to a chemical substance.",
    "PubChem CID": "The compound's ID number in PubChem, a free public chemistry database.",
    "RF active-class score": "The bundled Random Forest's output for its Active class. It is not a calibrated binding probability and does not distinguish agonists from antagonists.",
    "Descriptor coverage": "The fraction of required descriptors falling within the bundled reference min-max ranges. This is a coverage heuristic, not calibrated confidence or a fingerprint similarity test.",
    "Simulated target fit": "A computer estimate of how well a molecule may fit the receptor. It does not confirm binding in the laboratory.",
    "kcal/mol": "An energy unit used by Vina's scoring function. Scores compare poses under the same protocol; they are not experimentally measured binding free energies.",
    "LogP": "A measure of how well a compound dissolves in fat vs. water; affects how easily the body absorbs it.",
    "TPSA": "Topological Polar Surface Area. It relates to how easily a compound can cross cell membranes.",
    "HBD / HBA": "Hydrogen Bond Donors / Acceptors. These chemical groups affect solubility and how a compound interacts with its target.",
    "Rotatable Bonds": "A descriptor of molecular flexibility used in the Veber property filter.",
    "Evidence tier": "A rule-based review category from the available evidence. Missing required evidence leaves a candidate untiered; demonstration tiers do not reproduce the published research tiers.",
}


def render_workflow_page(step: int, title: str, description: str):
    """Common authentication, branding and guide for workflow pages."""
    from utils.auth import require_login, render_sidebar_user
    from utils.demo_session import is_demo_mode
    from utils.wizard import render_wizard_sidebar
    sb = require_login()
    apply_poster_style()
    render_sidebar_user(sb)
    render_wizard_sidebar(current_step=step)
    render_glossary_sidebar()
    mode = "Local demo" if is_demo_mode() else "Research workspace"
    count = len(st.session_state.get("compound_df", []))
    saved = f" · {count:,} candidate{'s' if count != 1 else ''}" if count else ""
    st.markdown(f'<div class="step-label">Step {step} of 5 <span>{mode}{saved}</span></div>',
                unsafe_allow_html=True)
    st.title(title, anchor=False)
    st.write(description)


def render_glossary_sidebar() -> None:
    """Persistent 'what do these terms mean' reference, collapsed by default in the sidebar."""
    with st.sidebar:
        with st.expander("Glossary"):
            for term, definition in GLOSSARY.items():
                st.markdown(f"**{term}**  \n<span class='glossary-definition'>{definition}</span>",
                            unsafe_allow_html=True)


def apply_poster_style():
    st.logo(str(Path(__file__).resolve().parents[1] / "assets" / "a2a_icap_logo.png"), size="large")
    st.html(Path(__file__).with_name("workspace.css"))

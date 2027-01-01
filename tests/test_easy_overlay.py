import asyncio
import json
import re

import pytest

from nous.engine.events import Mode, Token
from nous.server.experience import Experience, make_experience_app
from tools.overlay_browser import CHROME, Browser

pytestmark = pytest.mark.skipif(not CHROME, reason="Local Chrome is not installed")


def test_default_labels_are_plain_and_nerd_panel_keeps_the_secret_hidden(monkeypatch):
    monkeypatch.setenv("NOUS_DEV_FIXTURES", "1")

    async def run():
        async with Browser("manual&scale=.5&nogl") as browser:
            assert not await browser.evaluate("document.getElementById('nerd').open")
            visible = await browser.evaluate(
                """(()=>{const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let node;const texts=[];while(node=walker.nextNode()){const r=document.createRange();r.selectNodeContents(node);if([...r.getClientRects()].some(b=>b.width&&b.height))texts.push(node.textContent);}return texts.join(' ');})()"""
            )
            assert not re.search(
                r"\balpha\b|\blayers?\b|z[- ]?scores?|immune thresholds?", visible, re.IGNORECASE
            )
            await browser.evaluate("NousOverlay.fixture.pause()")
            mode = Mode(
                "telepathy",
                False,
                "Make tea.",
                99,
                phase="armed",
                remaining=10,
                round_id=99,
                injection="cats",
            )
            await browser.evaluate(f"NousOverlay.dispatch({json.dumps(mode.to_dict())})")
            assert await browser.evaluate(
                "document.getElementById('round-headline').textContent.includes('???')"
            )
            await browser.evaluate("document.getElementById('nerd').open=true")
            token = Token(
                0, "A quiet cup. ", None, {"scores": {"cats": 9}, "top": "cats", "margin": 9}, None
            )
            await browser.evaluate(f"NousOverlay.dispatch({json.dumps(token.to_dict())})")
            assert await browser.evaluate(
                "document.getElementById('nerd-values').textContent==='Hidden until the reveal'"
            )
            assert not await browser.evaluate(
                "document.getElementById('nerd').textContent.toLowerCase().includes('cats')"
            )
            await browser.evaluate("NousOverlay.step(1)")
            assert await browser.evaluate(
                "document.getElementById('countdown').textContent==='9s left'"
            )
            guessing = Mode(
                "telepathy", False, "Make tea.", 99, phase="guessing", remaining=8, round_id=99
            )
            await browser.evaluate(f"NousOverlay.dispatch({json.dumps(guessing.to_dict())})")
            assert await browser.evaluate(
                "document.getElementById('round-headline').textContent==='Guess what the AI is thinking!'"
            )
            reveal = Mode(
                "telepathy",
                False,
                "Make tea.",
                99,
                phase="reveal",
                reveal="cats",
                winner="Mum",
                probe_top="cats",
            )
            await browser.evaluate(f"NousOverlay.dispatch({json.dumps(reveal.to_dict())})")
            assert await browser.evaluate("document.getElementById('reveal').hidden")
            await browser.evaluate("NousOverlay.step(1.41)")
            assert await browser.evaluate(
                "!document.getElementById('reveal').hidden&&document.getElementById('reveal').textContent==='CATS'"
            )
            assert await browser.evaluate(
                "document.getElementById('winner').textContent==='Mum guessed it!'"
            )
            assert await browser.evaluate(
                "document.getElementById('countdown').textContent==='Revealed!'"
            )
            assert not browser.errors

    asyncio.run(run())


def test_welcome_button_opens_an_offline_recording_in_a_real_browser(monkeypatch, tmp_path):
    monkeypatch.setenv("NOUS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NOUS_DEV_FIXTURES", raising=False)

    async def run():
        experience = Experience()
        async with Browser(
            "manual&scale=.5&nogl",
            app_factory=lambda: make_experience_app(token="test-run", experience=experience),
            path="/welcome.html#test-run",
        ) as browser:
            assert await browser.evaluate("location.hash===''")
            assert await browser.evaluate(
                "document.getElementById('try-demo').textContent==='Try the demo'"
            )
            assert not await browser.evaluate("document.cookie.includes('nous_control')")
            experience.client_id = "incorrect-code"
            experience.login = {
                "status": "error",
                "stage": "login",
                "message": "Check the app code and retry.",
            }
            await asyncio.sleep(1.3)
            assert await browser.evaluate("!document.getElementById('app-help').hidden")
            assert await browser.evaluate(
                "document.getElementById('login').textContent==='Try login again'"
            )
            await browser.evaluate("document.getElementById('try-demo').click()")
            for _ in range(200):
                if await browser.evaluate("!!window.NousOverlay"):
                    break
                await asyncio.sleep(0.025)
            assert await browser.evaluate("location.pathname==='/overlay/'")
            for _ in range(100):
                if await browser.evaluate(
                    "document.getElementById('quality').textContent.includes('RECORDING')"
                ):
                    break
                await asyncio.sleep(0.02)
            assert await browser.evaluate(
                "document.getElementById('quality').textContent.includes('RECORDING')"
            )
            assert await browser.evaluate(
                "document.getElementById('source').textContent==='SIMULATED ×40'"
            )
            assert not browser.errors

    asyncio.run(run())


def test_uncertain_readout_clears_the_previous_label(monkeypatch):
    monkeypatch.setenv("NOUS_DEV_FIXTURES", "1")

    async def run():
        async with Browser("manual&scale=.5&nogl") as browser:
            await browser.evaluate("NousOverlay.fixture.pause()")

            def token(top):
                return Token(
                    0,
                    "",
                    None,
                    {"scores": {"war": 0.2, "ocean": 0.19}, "top": top, "margin": 0.01},
                    None,
                ).to_dict()

            await browser.evaluate(f"NousOverlay.dispatch({json.dumps(token('war'))})")
            assert (
                await browser.evaluate("document.getElementById('ai-guess').textContent")
                != "No clear thought yet"
            )
            await browser.evaluate(f"NousOverlay.dispatch({json.dumps(token(None))})")
            assert (
                await browser.evaluate("document.getElementById('ai-guess').textContent")
                == "No clear thought yet"
            )
            await browser.evaluate(
                f"NousOverlay.dispatch({json.dumps(Mode('telepathy', False, 'Make tea', 1, phase='armed').to_dict())})"
            )
            await browser.evaluate(f"NousOverlay.dispatch({json.dumps(token(None))})")
            assert (
                await browser.evaluate("document.getElementById('ai-guess').textContent")
                == "Hidden until the reveal"
            )
            assert not browser.errors

    asyncio.run(run())


def test_stream_text_markdown_idle_history_and_active_crowd_only(monkeypatch, tmp_path):
    monkeypatch.setenv("NOUS_DEV_FIXTURES", "1")

    async def run():
        async with Browser("manual&scale=.5&nogl") as browser:
            await browser.evaluate("NousOverlay.fixture.pause();NousOverlay.reset()")

            async def dispatch(event):
                await browser.evaluate(f"NousOverlay.dispatch({json.dumps(event)})")

            await dispatch(Mode("war", False, "Explain a morning routine.", 1).to_dict())
            # The format markers deliberately cross model-event boundaries.
            for i, piece in enumerate(
                ["**Wake ", "Up** ", "and *make tea*. <img src=x onerror=alert(1)>"]
            ):
                await dispatch(
                    Token(
                        i, piece, None, {"scores": {}, "top": None, "margin": 0}, "ocean"
                    ).to_dict()
                )
            await browser.evaluate("NousOverlay.step(1)")
            assert await browser.evaluate(
                "document.getElementById('answer').textContent.startsWith('Wake Up and make tea.')"
            )
            assert await browser.evaluate(
                "[...document.querySelectorAll('#answer strong')].map(n=>n.textContent).join('')==='Wake Up'"
            )
            assert await browser.evaluate(
                "[...document.querySelectorAll('#answer em')].map(n=>n.textContent).join('')==='make tea'"
            )
            assert not await browser.evaluate("document.querySelector('#answer img')!==null")
            assert await browser.evaluate(
                "[...document.querySelectorAll('#answer span')].every(n=>getComputedStyle(n).color==='rgb(241, 233, 214)'&&getComputedStyle(n).textDecorationLine==='none')"
            )
            assert await browser.evaluate(
                "getComputedStyle(document.getElementById('answer')).textShadow.includes('91, 140, 255')"
            )
            for target in ("colour-label", "prompt", "share-legend", "pushes"):
                selector = "#share-legend span" if target == "share-legend" else f"#{target}"
                if target == "share-legend":
                    await dispatch(
                        {
                            "kind": "tick",
                            "shares": {"ocean": 0.75, "Neutral": 0.25},
                            "beta": 1,
                            "top_pushers": [],
                        }
                    )
                assert await browser.evaluate(
                    f"[...document.querySelectorAll('{selector}')].every(n=>parseFloat(getComputedStyle(n).fontSize)>=22)"
                )
            await dispatch(Mode("war", False, "Pack a bag.", 2).to_dict())
            assert await browser.evaluate(
                "document.querySelector('#history b').textContent==='No clear thought'"
            )
            assert await browser.evaluate(
                "[...document.querySelectorAll('#history strong')].map(n=>n.textContent).join('')==='Wake Up'"
            )
            assert await browser.evaluate(
                "(()=>{const r=document.getElementById('history').getBoundingClientRect();return r.left>=1600*(innerWidth/1920);})()"
            )
            assert await browser.evaluate(
                "getComputedStyle(document.querySelector('#history article')).opacity==='1'"
            )
            for label, count, visible in (
                ("SIMULATED ×0", None, False),
                ("SIMULATED ×40", 40, True),
                ("LIVE", None, True),
            ):
                await dispatch(
                    {"kind": "badge", "label": label, "quality": None, "simulated_users": count}
                )
                assert (
                    await browser.evaluate("!document.getElementById('source').hidden") == visible
                )
                assert await browser.evaluate("document.getElementById('sim-source').hidden")
            await dispatch(
                {"kind": "badge", "label": "LIVE", "quality": None, "simulated_users": 40}
            )
            assert await browser.evaluate(
                "!document.getElementById('sim-source').hidden&&document.getElementById('sim-source').textContent==='SIMULATED ×40'"
            )
            await browser.evaluate("NousOverlay.step(2)")
            (tmp_path / "stream-readability.png").write_bytes(await browser.screenshot())
            assert not browser.errors

    asyncio.run(run())


def test_history_titles_follow_readout_and_survive_reconnect(monkeypatch):
    from nous.concepts.library import load_concepts
    from nous.server.state import ViewState

    monkeypatch.setenv("NOUS_DEV_FIXTURES", "1")

    async def run():
        async with Browser("manual&scale=.5&nogl") as browser:
            await browser.evaluate("NousOverlay.fixture.pause();NousOverlay.reset()")
            state = ViewState(load_concepts())
            await browser.evaluate(
                f"NousOverlay.dispatch({json.dumps(state.snapshot().to_dict())})"
            )

            async def emit(event):
                state.apply(event)
                await browser.evaluate(f"NousOverlay.dispatch({json.dumps(event.to_dict())})")

            # Applied team and raw scores deliberately disagree with the chosen readout.
            for answer, top in enumerate(("ocean", "space", None), start=1):
                await emit(Mode("war", False, "Make tea.", answer))
                if top is None:
                    await emit(
                        Token(
                            0,
                            "A warm ",
                            "space",
                            {"scores": {"ocean": 9}, "top": "ocean", "margin": 2},
                            "space",
                        )
                    )
                await emit(
                    Token(
                        1,
                        "cup of tea. ",
                        "space",
                        {"scores": {"ocean": 9}, "top": top, "margin": 2},
                        "space",
                    )
                )
                await browser.evaluate("NousOverlay.step(1)")
            await emit(Mode("war", False, "Pack a bag.", 4))
            titles = "[...document.querySelectorAll('#history b')].map(n=>n.textContent)"
            expected = ["Ocean", "Space", "No clear thought"]
            assert await browser.evaluate(titles) == expected
            await browser.evaluate(
                f"NousOverlay.dispatch({json.dumps(state.snapshot().to_dict())})"
            )
            assert await browser.evaluate(titles) == expected
            assert not browser.errors

    asyncio.run(run())


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_welcome_and_control_responsive_and_keyboard_visible(width, height, monkeypatch, tmp_path):
    from nous.server.app import create_app

    monkeypatch.setenv("NOUS_DATA_DIR", str(tmp_path))

    async def run():
        async with Browser(
            "", width, height,
            app_factory=lambda: make_experience_app(token="test-run", experience=Experience()),
            path="/welcome.html#test-run",
        ) as browser:
            assert await browser.evaluate(
                "document.body.scrollWidth===innerWidth&&document.documentElement.scrollWidth===innerWidth"
            )
            assert await browser.evaluate(
                "document.getElementById('connect-path').getAttribute('aria-expanded')==='false'"
            )
            await browser.evaluate("document.getElementById('connect-path').click()")
            assert await browser.evaluate(
                "!document.getElementById('twitch-steps').hidden&&"
                "document.getElementById('connect-path').getAttribute('aria-expanded')==='true'"
            )
            await browser.evaluate("document.getElementById('connect-path').focus()")
            assert await browser.evaluate(
                "document.activeElement.id==='connect-path'&&"
                "document.getElementById('connect-path').getBoundingClientRect().height>=44"
            )
            assert not browser.errors
        switches = []
        async with Browser(
            "", width, height,
            app_factory=lambda: create_app(control_token="test-run", switch_mode=switches.append),
            path="/control#test-run",
        ) as browser:
            assert await browser.evaluate("location.hash===''")
            assert await browser.evaluate("document.documentElement.scrollWidth===innerWidth")
            assert await browser.evaluate(
                "[...document.querySelectorAll('button')].every(b=>b.getBoundingClientRect().height>=44)"
            )
            assert await browser.evaluate(
                "document.querySelector('a.button-link').getAttribute('href')==='/overlay/'"
            )
            await browser.evaluate("document.querySelector('[data-mode=war]').click()")
            for _ in range(40):
                if switches:
                    break
                await asyncio.sleep(0.025)
            assert switches == ["war"]
            for _ in range(40):
                if await browser.evaluate("document.getElementById('status').textContent.includes('queued')"):
                    break
                await asyncio.sleep(0.025)
            assert await browser.evaluate(
                "document.getElementById('status').textContent.startsWith('Command queued.')"
            )
            assert not browser.errors

    asyncio.run(run())


def test_overlay_centers_non_16_by_9_without_stretching(monkeypatch):
    monkeypatch.setenv("NOUS_DEV_FIXTURES", "1")

    async def run():
        async with Browser("manual&scale=.5&nogl", 1440, 900) as browser:
            bounds = await browser.evaluate(
                "(()=>{const b=document.getElementById('stage').getBoundingClientRect();"
                "return {x:b.x,y:b.y,width:b.width,height:b.height};})()"
            )
            assert bounds == pytest.approx({"x": 0, "y": 45, "width": 1440, "height": 810})
            assert not browser.errors

    asyncio.run(run())

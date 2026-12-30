from playwright.sync_api import sync_playwright, expect
from pathlib import Path
import os
import sys
import tempfile
import threading
from unittest.mock import patch
from werkzeug.serving import make_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app as project
from test_app import MemorySheet

BASE = ""
OUT = None
def inspect_page(page, label):
    page.goto(BASE+'/?ref=instagram',wait_until='domcontentloaded')
    page.wait_for_timeout(2000)
    assert page.evaluate('document.documentElement.scrollWidth === innerWidth'),label
    if OUT: page.screenshot(path=str(OUT/f'fixed-{label}-hero.png'))
    assert page.locator('h1').is_visible()
    for i in range(70):
        end=page.evaluate('''()=>{window.scrollBy({top:Math.round(innerHeight*.8),behavior:"instant"});return Math.ceil(scrollY+innerHeight)>=document.documentElement.scrollHeight-3}''')
        page.wait_for_timeout(80)
        if end:
            page.wait_for_timeout(150)
            if page.evaluate('Math.ceil(scrollY+innerHeight)>=document.documentElement.scrollHeight-3'): break
    page.wait_for_timeout(600)
    # Only visible images need to load; the about photo is intentionally hidden on narrow screens.
    assert page.locator('img').evaluate_all('imgs=>imgs.filter(i=>i.getClientRects().length).every(i=>i.complete && i.naturalWidth>0)'), label
    assert page.locator('footer a').filter(has_text='Ubicación').get_attribute('href').endswith('g_st=ic')
    page.evaluate('scrollTo(0,0)'); page.wait_for_timeout(250)

def hold_with_pointer(page,context,mobile):
    hold=page.locator('#hold-unlock')
    hold.scroll_into_view_if_needed()
    box=hold.bounding_box(); pt={'x':box['x']+box['width']/2,'y':box['y']+box['height']/2}
    if mobile:
        cdp=context.new_cdp_session(page)
        cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[pt]})
        page.wait_for_timeout(1600)
        cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
    else:
        page.mouse.move(pt['x'],pt['y']); page.mouse.down(); page.wait_for_timeout(220); page.mouse.up()
        assert page.locator('#access-form').is_hidden()
        page.mouse.down(); page.wait_for_timeout(1600); page.mouse.up()
    expect(page.locator('#access-form')).to_be_visible()

def run_browser_tests():
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE'),headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--no-proxy-server'])
        for label,width,height,mobile,full in [('desktop',1440,900,False,True),('laptop',1024,768,False,False),('901',901,700,False,False),('tablet',768,1024,True,False),('iphone',390,844,True,True),('small',320,568,True,False)]:
            context=browser.new_context(viewport={'width':width,'height':height},is_mobile=mobile,has_touch=mobile,device_scale_factor=1)
            # Third-party fonts, maps, social links, and music are not fetched.
            context.route('**/*',lambda r:r.continue_() if r.request.url.startswith(BASE) else r.fulfill(status=200,content_type='text/html',body='External service not tested'))
            page=context.new_page(); errors=[]; bad=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('response',lambda r:bad.append((r.status,r.url)) if r.status>=400 and '/static/' in r.url and r.url.startswith(BASE) else None)
            inspect_page(page,label)
            if mobile:
                expect(page.locator('#nav-menu-toggle')).to_be_visible()
                expect(page.locator('#nav-links')).to_be_hidden()
                page.locator('#nav-menu-toggle').click()
                expect(page.locator('#nav-links')).to_be_visible()
                if OUT: page.screenshot(path=str(OUT/f'fixed-{label}-menu.png'))
                page.locator('#nav-links a[href="#proximamente"]').click()
                expect(page.locator('#nav-links')).to_be_hidden()
            else:
                expect(page.locator('#nav-links')).to_be_visible()
                expect(page.locator('#nav-menu-toggle')).to_be_hidden()
                # The fixed player may never overlap a visible CTA if collapsed.
                assert page.evaluate('''()=>{const b=document.querySelector("#sp-toggle");const r=b.getBoundingClientRect(); return getComputedStyle(b).visibility==="hidden" || Array.from(document.querySelectorAll(".hero-cta a")).every(a=>{const s=a.getBoundingClientRect();return !(r.left<s.right && r.right>s.left && r.top<s.bottom && r.bottom>s.top)})}'''),label
                page.locator('#nav-links a[href="#proximamente"]').click()
            page.locator('#open-access-protocol').click(timeout=10000)
            expect(page.locator('#access-modal')).to_be_visible()
            page.wait_for_timeout(450)
            expect(page.locator('#access-form')).to_be_hidden()
            expect(page.locator('#access-success')).to_be_hidden()
            expect(page.locator('#access-duplicate')).to_be_hidden()
            assert page.evaluate('document.activeElement.classList.contains("access-close")')
            assert page.evaluate('document.querySelector("nav").inert')
            if OUT: page.screenshot(path=str(OUT/f'fixed-{label}-locked.png'))
            if full:
                hold_with_pointer(page,context,mobile)
                page.locator('input[name=email]').fill('bad')
                page.locator('#access-form button').click()
                assert not page.locator('input[name=email]').evaluate('e=>e.validity.valid')
                email=f'{label}@example.invalid'
                page.locator('input[name=email]').fill(email)
                page.locator('input[name=instagram]').fill('@qa')
                with page.expect_response(lambda r:r.url.endswith('/waitlist')) as info: page.locator('#access-form button').click()
                assert info.value.status==200
                token=info.value.json()['token']
                assert len(token)==32
                expect(page.locator('#access-form')).to_be_hidden()
                expect(page.locator('#access-success')).to_be_visible()
                expect(page.locator('#access-token')).to_have_text(token)
                expect(page.locator('#access-expiry')).not_to_be_empty()
                assert page.locator('.access-close').evaluate('e=>{const r=e.getBoundingClientRect();const p=e.closest(".access-panel").getBoundingClientRect();return r.top>=p.top && r.bottom<=p.bottom}')
                if OUT: page.screenshot(path=str(OUT/f'fixed-{label}-success.png'))
                page.keyboard.press('Escape')
                expect(page.locator('#access-modal')).to_be_hidden()
                assert not page.locator('#main-nav').evaluate('e=>e.inert')
                page.locator('#open-access-protocol').click()
                page.locator('#hold-unlock').focus()
                page.keyboard.press('Space')
                expect(page.locator('#access-form')).to_be_visible()
                page.locator('input[name=email]').fill(email)
                with page.expect_response(lambda r:r.url.endswith('/waitlist')) as info: page.locator('#access-form button').click()
                assert info.value.json()['already_registered']
                assert 'token' not in info.value.json()
                expect(page.locator('#access-success')).to_be_hidden()
                expect(page.locator('#access-duplicate')).to_be_visible()
                expect(page.locator('#access-form')).to_be_hidden()
                assert page.locator('#access-token').inner_text()=='—'
            page.keyboard.press('Escape')
            expect(page.locator('#access-modal')).to_be_hidden()
            # Player expand/collapse in a clear area; embed navigation is mocked.
            page.locator('#estilos').scroll_into_view_if_needed(); page.wait_for_timeout(600)
            expect(page.locator('#sp-toggle')).to_be_visible()
            page.locator('#sp-toggle').click()
            expect(page.locator('#sp-toggle')).to_have_attribute('aria-expanded','true')
            assert 'open.spotify.com/embed/' in page.locator('#sp-iframe').get_attribute('src')
            page.locator('#sp-toggle').click()
            expect(page.locator('#sp-toggle')).to_have_attribute('aria-expanded','false')
            assert not errors and not bad,(label,errors,bad)
            print('PASS',label, 'layout + nav + modal + player' + (' + registration and duplicate' if full else ''),flush=True)
            context.close()
        browser.close()


if __name__ == "__main__":
    sheet = MemorySheet()
    project.app.config.update(WAITLIST_RATE_LIMIT=0, ACCESS_RATE_LIMIT=0)
    output = os.environ.get("TEST_SCREENSHOTS")
    if output:
        OUT = Path(output)
        OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as state, patch.object(project, "STATE_DIR", Path(state)), patch.object(project, "get_sheet", return_value=sheet):
        server = make_server("127.0.0.1", 0, project.app, threaded=True)
        BASE = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            run_browser_tests()
        finally:
            server.shutdown()
            thread.join()

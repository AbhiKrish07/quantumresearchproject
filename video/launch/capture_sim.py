import uuid, sys
from playwright.sync_api import sync_playwright
base="http://localhost:8000"; out="video/launch/shots/"
with sync_playwright() as p:
    b=p.chromium.launch(); pg=b.new_page(viewport={"width":1440,"height":900},device_scale_factor=2)
    r=pg.context.request
    r.post(base+"/api/auth/signup",data={"email":f"film-{uuid.uuid4().hex}@example.com","name":"Researcher","password":"test-password-123"})
    r.patch(base+"/api/me",data={"settings":{"onboarding_complete":1}})
    pg.goto(base+"/app",wait_until="domcontentloaded"); pg.wait_for_selector("#q-home"); pg.wait_for_timeout(800)
    pg.screenshot(path=out+"home.png")
    pg.evaluate("show('sim')"); pg.get_by_text("GHZ",exact=True).first.click(); pg.wait_for_timeout(2500); pg.screenshot(path=out+"sim.png",full_page=True)
    for t,n in (("3D circuit","sim3d"),("Bloch spheres","bloch"),("Results","simres")):
        try: pg.get_by_text(t,exact=True).last.click(timeout=3000); pg.wait_for_timeout(2500); pg.get_by_text(t,exact=True).last.scroll_into_view_if_needed(); pg.screenshot(path=out+n+".png")
        except Exception as e: print(t,"skip")
    pg.get_by_text("Communication simulator",exact=True).first.click(); pg.wait_for_timeout(2000); pg.screenshot(path=out+"comm.png")
    print([x for x in pg.locator("button:visible").all_inner_texts() if x.strip()][:40])
    b.close()

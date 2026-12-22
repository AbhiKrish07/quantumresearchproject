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
    pg.fill("#q-home","/research How does BB84 detect an eavesdropper? Simulate it"); pg.click("#send-home")
    try: pg.get_by_role("button",name="Keep hosted providers off").click(timeout=4000)
    except Exception: pass
    pg.wait_for_timeout(14000); pg.screenshot(path=out+"run.png")
    for tab in ("Report","Results","Evidence","Circuit","3D"):
        try: pg.get_by_text(tab,exact=True).first.click(timeout=2000); pg.wait_for_timeout(1200); pg.screenshot(path=out+tab.lower()+".png")
        except Exception as e: print(tab,"skip")
    for js,name in (("show('sim')","sim"),("show('rev')","review"),("show('lib')","library")):
        pg.evaluate(js); pg.wait_for_timeout(1500); pg.screenshot(path=out+name+".png")
    b.close()

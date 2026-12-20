import sys, json; sys.path.insert(0, ".")
from cap import *
Q = "How does Grover search achieve a quadratic speedup?"
G = json.load(open("data.json"))["grover_circuit"]
def scroll(c, dy, steps=12, dt=.25):
    c.page.mouse.move(900, 500)
    for _ in range(steps): c.page.mouse.wheel(0, dy / steps); c.page.wait_for_timeout(int(dt * 1000 / 1))
@scene
def conv(c):
    c.at(.8); c.type("#q-home", Q, 62); c.at(6.2); c.page.keyboard.press("Enter")
    c.at(11); scroll(c, 900, 10, .55); c.at(18); scroll(c, 700, 8, .5)
    c.at(25); c.click("#tabs a[data-tab=results]") if c.page.locator("#tabs a[data-tab=results]").count() else None
    c.at(27); c.page.evaluate("document.querySelector('#pscroll').scrollTo({top:0,behavior:'smooth'})")
@scene
def sim(c):
    c.at(.4); c.click(".nav[data-v=sim]"); c.at(1.4)
    c.click(".gchip >> text=/^H$/"); c.click("td.cell >> nth=0"); c.at(3.4)
    c.click(".gchip >> text=/^CX$/"); c.click("td.cell >> nth=1"); c.click("td.cell >> nth=10"); c.at(5.6)
    c.click("td.cell >> nth=11"); c.click("td.cell >> nth=20"); c.at(7.6)
    c.click("text=3D circuit"); c.at(10); c.click("text=Bloch spheres"); c.at(12.2); c.click("text=Qiskit lab"); c.at(13.6); c.page.evaluate("typeof runLab===\"function\"&&document.querySelector(\"#labout\")&&runLab()")
@scene
def adv(c):
    c.at(.4); c.click(".nav[data-v=home]"); c.page.evaluate("newChat()"); c.at(.9); c.type("#q-home", "/advantage grover", 60); c.at(2.9); c.page.keyboard.press("Enter")
@scene
def rev(c):
    c.at(.4); c.click(".nav[data-v=rev]"); c.at(1.6); c.page.evaluate("revSample('real')"); c.at(5); scroll(c, 500, 6, .4)
@scene
def ws(c):
    c.at(.4); c.type("#q-home", "hi", 120); c.page.keyboard.press("Enter"); c.at(3.4)
    c.page.locator("#sidelist .item").first.hover(); c.at(4.0); c.click("#sidelist .item .x[title=Rename]"); c.at(4.5); c.page.keyboard.type("Grover study notes", delay=70); c.page.keyboard.press("Enter"); c.at(6.4)
    c.page.evaluate("openArtifact('sim'," + json.dumps(G) + ")")
@scene
def cmds(c):
    c.at(.5); c.click("#q-home"); c.page.keyboard.type("/", delay=100); c.at(2.2); c.page.keyboard.type("re", delay=140); c.at(3.6); c.page.keyboard.press("Backspace"); c.page.keyboard.press("Backspace"); c.at(4.2)
    for _ in range(4): c.page.keyboard.press("ArrowDown"); c.page.wait_for_timeout(380)
    c.at(7.5); c.page.keyboard.type("orch", delay=130); c.at(10); c.page.evaluate("document.querySelector('#q-home').value=''; document.querySelector('#q-home').dispatchEvent(new Event('input'))")
@scene
def agentrun(c):
    c.at(.5); c.type("#q-home", "/agent " + Q, 45); c.at(3.2); c.page.keyboard.press("Enter"); c.at(17)
@scene
def simtabs(c):
    c.at(.4); c.click(".nav[data-v=sim]"); c.at(1.2); c.click("#simseg >> text=Describe"); c.at(2.6)
    c.page.evaluate("document.querySelector('#descq')&&document.querySelector('#descq').focus()"); c.page.keyboard.type("A 3-qubit GHZ state, then measure all qubits", delay=40); c.at(6.2)
    c.click("#simseg >> text=Tutorials"); c.at(8.2); c.page.evaluate("(()=>{const e=document.querySelector('#simbody [onclick*=openLesson]');e&&e.click()})()"); c.at(11.2)
    c.page.evaluate("(()=>{const e=document.querySelector('#simbody [onclick*=\"tstep\"], #simbody .btn.pri');e&&e.click()})()"); c.at(13)
    c.click("#simseg >> text=Optimizer"); c.at(15.2); c.page.evaluate("(()=>{const e=document.querySelector('#simbody [onclick*=runOpt]');e&&e.click()})()")
@scene
def labhw(c):
    c.at(.4); c.click(".nav[data-v=sim]"); c.at(1); c.page.evaluate("loadCircuit(" + json.dumps(G) + ")"); c.at(2.6); c.click("text=3D circuit"); c.at(5.4); c.page.evaluate("document.querySelector('#simout').scrollIntoView({behavior:'smooth'})")
    c.click("text=Qiskit lab"); c.at(7.6); c.page.evaluate("document.querySelector('#labout')&&runLab()"); c.at(11.5); scroll(c, 700, 8, .35); c.at(15); c.page.evaluate("(()=>{const b=[...document.querySelectorAll('button')].find(x=>/emulator/i.test(x.textContent));b&&b.click()})()")
@scene
def libacct(c):
    c.at(.5); c.click(".nav[data-v=lib]"); c.at(3.4); c.click(".nav[data-v=rep]"); c.at(6.4); c.page.evaluate("show('acct')"); c.at(10)
@scene
def tour(c):
    c.at(.4); c.page.evaluate("show('demo')"); c.at(1.6); c.page.mouse.move(700, 330, steps=20); c.at(3); c.page.mouse.move(700, 560, steps=20)
@scene
def revauto(c):
    c.at(.4); c.click(".nav[data-v=rev]"); c.at(1.6); c.page.evaluate("REV.lib='auto';renderRev()"); c.at(3.2); c.page.evaluate("revSample('real')"); c.at(19)

# ---- showcase scenes (communication simulator) ----
SC1 = "Metro fibre link, 40 km, 3% noise, an eavesdropper on half the photons"
@scene
def comm1(c):
    c.at(.5); c.page.evaluate("newChat()"); c.at(.9); c.type("#q-home", "/communicate", 70); c.at(3.0); c.page.keyboard.press("Enter")
    c.at(5.0); c.type("#q-home", SC1, 48); c.at(10.5); c.page.keyboard.press("Enter")
    c.at(24)
    c.page.evaluate("document.querySelector('#pscroll')&&document.querySelector('#pscroll').scrollTo({top:0})")
@scene
def comm2(c):
    c.at(.4); c.page.evaluate("newChat()"); c.type("#q-home", "/communicate Metro fibre link, 40 km, 3% noise, an eavesdropper on half the photons", 8); c.page.keyboard.press("Enter"); c.at(6)
    for k, t in (("charts", 7.5), ("explain", 13), ("data", 18), ("sim", 22)):
        c.click(f"#cp-tabs button[data-pc={k}]"); c.at(t)
@scene
def comm3(c):
    c.at(.4); c.page.evaluate("show('comm')"); c.at(1.2)
    for i, (proto, sc, eve) in enumerate([("bb84", "hospital", 0), ("b92", "data-center", 0), ("e91", "space", 0), ("qrng", "lab", 0), ("network", "metro-fiber", 0)]):
        c.page.evaluate(f"(()=>{{const s=document.getElementById('comm-scenario');s.value='{sc}';s.dispatchEvent(new Event('change'));const p=document.getElementById('comm-protocol');p.value='{proto}';p.dispatchEvent(new Event('change'));runConfiguredCommunication()}})()")
        c.at(2.2 + i * 6.4); c.page.evaluate("(document.querySelector('.q3-view')||document.getElementById('comm-tabs')).scrollIntoView({behavior:'smooth',block:'center'})")
        c.at(1.2 + (i + 1) * 6.4)
@scene
def comm4(c):
    c.at(.4); c.page.evaluate("show('comm')"); c.at(1)
    c.page.evaluate("(()=>{const s=document.getElementById('comm-scenario');s.value='living-room';s.dispatchEvent(new Event('change'));document.getElementById('comm-protocol').value='bb84';document.getElementById('comm-transmissions').value=4000;document.getElementById('comm-noise').value=0;document.getElementById('comm-noise').dispatchEvent(new Event('input'));document.getElementById('comm-eve').value=0;document.getElementById('comm-message').value='Patient records are ready for transfer.';runConfiguredCommunication()})()")
    c.at(5.5); c.click("#comm-tabs button >> text=Results"); c.at(7)
    c.page.evaluate("(()=>{const e=[...document.querySelectorAll('#comm-run-result *')].find(x=>x.children.length==0&&/^Key use/.test(x.textContent));(e||document.getElementById('comm-run-result')).scrollIntoView({behavior:'smooth',block:'center'})})()"); c.at(14)
@scene
def comm5(c):
    c.at(.6); c.page.evaluate("newChat()"); c.click("#qpet-launch"); c.at(2.2)
    c.page.evaluate("qpetRun('comm','Metro fibre link, 40 km, 3% noise, an eavesdropper on half the photons')"); c.at(12)

if __name__ == "__main__":
    n = sys.argv[1]; rec(n, float(sys.argv[2]) if len(sys.argv) > 2 else 30, SCENES[n], url="http://localhost:8000/app")

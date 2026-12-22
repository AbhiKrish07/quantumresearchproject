"""Derive the 1080x1920 cut from film_long.html (same timing, re-laid scenes)."""
s = open('film_long.html').read()
def sub(a, b, n=1):
    global s
    assert s.count(a) >= 1, a
    s = s.replace(a, b) if n == 0 else s.replace(a, b, n)
sub('#stage{position:relative;width:1920px;height:1080px', '#stage{position:relative;width:1080px;height:1920px')
sub('canvas#gl{position:absolute;inset:0;width:1920px;height:1080px}', 'canvas#gl{position:absolute;inset:0;width:1080px;height:1920px}')
sub('renderer.setSize(1920,1080,false)', 'renderer.setSize(1080,1920,false)')
sub('PerspectiveCamera(32,16/9,.1,100)', 'PerspectiveCamera(56,9/16,.1,100)')
# sky
sub('width="1920" height="1080"></canvas>', 'width="1080" height="1920"></canvas>')
sub('left:760px;top:270px;width:400px;height:400px', 'left:340px;top:640px;width:400px;height:400px')
sub('top:730px;font-size:100px', 'top:1130px;font-size:100px')
sub('createLinearGradient(0,0,0,1080); g.addColorStop(0,"#7b83cf")', 'createLinearGradient(0,0,0,1920); g.addColorStop(0,"#7b83cf")')
sub('sky.fillRect(0,0,1920,1080)', 'sky.fillRect(0,0,1080,1920)')
sub('sky.drawImage(clouds, -90-(t-8.4)*34, -(k-1)*540, 2400*k, 1080*k)', 'sky.drawImage(clouds, -1150-(t-8.4)*34, 840-(k-1)*540, 2400*k, 1080*k); sky.drawImage(clouds, -40-(t-8.4)*20, -40, 1500*k, 675*k)')
# tiles: two columns
a = s.index('const tileDefs'); b = s.index('const greys')
s = s[:a] + '''const tileDefs = [["arXiv",60,270,460,250],["OpenAlex",560,270,460,250],["Semantic\\nScholar",60,550,560,250],["Crossref",660,550,360,250],["your PDFs",60,830,440,250],["Qiskit",540,830,480,250],["IBM Quantum",60,1110,600,250],["IQM",700,1110,320,250],["AWS Braket",60,1390,560,250],["Zotero",660,1390,360,250]];
''' + s[b:]
sub('const lit = {0:[13.1,"#b8755a"],1:[13.85,"#6a62cf"],2:[14.6,"#4f7fc4"]};', 'const lit = {0:[13.1,"#b8755a"],1:[13.85,"#6a62cf"],2:[14.6,"#4f7fc4"]};')
sub('circle(${ease(prog(t,10.15,10.6))*1750}px at 960px 470px)', 'circle(${ease(prog(t,10.15,10.6))*1750}px at 540px 840px)')
# pill, cursor
sub('calc(-50% - ${up*470}px)) scale(${', 'calc(-50% - ${up*660}px)) scale(${.76*')
sub('let cx = lerp(1750,1430,cp), cy = lerp(1000,650,cp); [[cp2,360,300],[cp3,880,290],[cp4,1480,300]]', 'let cx = lerp(1000,800,cp), cy = lerp(1750,1200,cp); [[cp2,300,420],[cp3,790,430],[cp4,370,700]]')
# quotes, maths, report
sub('110,120,-4],', '70,440,-3],'); sub('"",1090,200,3.5],', '"",290,860,3],'); sub('"." ,540,640,-1.5]]', '"." ,120,1300,-1.5]]')
sub('left:360px;top:210px;width:1200px;height:660px', 'left:-60px;top:630px;width:1200px;height:660px')
sub('left:380px;top:250px;width:1160px', 'left:-40px;top:660px;width:1160px')
sub('scale(${lerp(.3,1,spring(t-19.0,2,.66))*', 'scale(${.84*lerp(.3,1,spring(t-19.0,2,.66))*')
sub('scale(${lerp(.3,1,spring(t-32.15,2,.64))*', 'scale(${.86*lerp(.3,1,spring(t-32.15,2,.64))*')
# eavesdropper panel
sub('left:240px;top:110px;width:1440px;height:860px', 'left:-180px;top:520px;width:1440px;height:860px')
sub('scale(${lerp(.85,1,k)*', 'scale(${.72*lerp(.85,1,k)*')
# end card
sub('.type{position:absolute;left:0;right:0;top:484px;text-align:center;color:#fff;font-size:92px', '.type{position:absolute;left:0;right:0;top:905px;text-align:center;color:#fff;font-size:76px')
sub('top:420px;display:flex;justify-content:center;align-items:center;gap:36px;color:#fff;font-size:128px', 'top:860px;display:flex;justify-content:center;align-items:center;gap:28px;color:#fff;font-size:96px')
sub('style="width:180px;height:180px"></span>Qubit', 'style="width:140px;height:140px"></span>Qubit')
sub('top:660px;font-size:46px', 'top:1070px;font-size:46px')
# desk: pull the burst windows into the narrow frame and stack them higher
sub('c.g.position.set(lerp(0,c.x,k)*(1+b*.5), lerp(1.3,c.y,k)', 'c.g.position.set(lerp(0,c.x*.52,k)*(1+b*.5), lerp(1.3,c.y*1.45-.25,k)')
open('film_vert.html','w').write(s)
# keep the labels of the tiles behind the pill readable
sub('d.textContent = s; d.style.background = greys[i];', 'd.textContent = s; d.style.background = greys[i]; if(y===830) d.style.paddingBottom = "130px";')
open('film_vert.html','w').write(s)

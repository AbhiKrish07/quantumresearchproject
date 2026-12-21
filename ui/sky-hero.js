(() => {
  const screens = {
    workspace: 'Research workspace with question composer',
    simulator: 'Quantum circuit simulator with a Bell state',
    communication: 'Quantum communication simulator with protocol controls',
    review: 'Paper review workspace'
  };
  const screen = document.getElementById('sky-screen');
  document.querySelectorAll('[data-preview]').forEach(button => {
    button.addEventListener('click', () => {
      const name = button.dataset.preview;
      if (!screen || !screens[name]) return;
      screen.src = '/static/screenshots/' + name + '.jpg';
      screen.alt = screens[name];
      document.querySelectorAll('[data-preview]').forEach(b => b.setAttribute('aria-pressed', String(b === button)));
    });
  });
  const hero = document.querySelector('.sky-hero');
  const canvas = document.getElementById('sky-grass-canvas');
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!hero || !canvas || reduce || !matchMedia('(pointer: fine)').matches) return;
  const gl = canvas.getContext('webgl', {alpha:true, premultipliedAlpha:true, antialias:false});
  if (!gl) return;
  function shader(type, source) {
    const s = gl.createShader(type);
    gl.shaderSource(s, source); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error('Shader unavailable');
    return s;
  }
  try {
    const program = gl.createProgram();
    gl.attachShader(program, shader(gl.VERTEX_SHADER,
      'attribute vec2 p; varying vec2 uv; void main(){uv=vec2(p.x*.5+.5,.5-p.y*.5);gl_Position=vec4(p,0.,1.);}'));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER,
      'precision mediump float; uniform sampler2D image; varying vec2 uv; void main(){vec3 c=texture2D(image,uv).rgb;float m=max(c.r,c.g);float a=1.-smoothstep(.05,.26,c.b-m);c.b=min(c.b,m+.02);gl_FragColor=vec4(c*a,a);}'));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1,1,-1,-1,1,1,1]), gl.STATIC_DRAW);
    const p = gl.getAttribLocation(program, 'p');
    gl.enableVertexAttribArray(p); gl.vertexAttribPointer(p, 2, gl.FLOAT, false, 0, 0);
    const texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER].forEach(k => gl.texParameteri(gl.TEXTURE_2D,k,gl.LINEAR));
    [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T].forEach(k => gl.texParameteri(gl.TEXTURE_2D,k,gl.CLAMP_TO_EDGE));
    canvas.width = 1000; canvas.height = 429;
    gl.viewport(0,0,canvas.width,canvas.height);
    const video = document.createElement('video');
    video.muted = true; video.playsInline = true; video.preload = 'auto';
    let target = 0, seeking = false, ready = false, last = 0;
    function draw() {
      if (video.readyState < 2) return;
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGB,gl.RGB,gl.UNSIGNED_BYTE,video);
      gl.clearColor(0,0,0,0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
      canvas.parentElement.classList.add('is-live');
    }
    video.addEventListener('loadeddata', () => { ready = true; draw(); });
    video.addEventListener('seeked', () => { seeking = false; draw(); });
    function tick(now) {
      if (!hero.isConnected) return;
      if (ready && !document.hidden && !seeking && now-last>100 && Number.isFinite(video.duration)) {
        const time = target * Math.max(0,video.duration-.05);
        if (Math.abs(video.currentTime-time)>.12) {
          seeking = true; last = now; video.currentTime = time;
        }
      }
      requestAnimationFrame(tick);
    }
    hero.addEventListener('pointermove', e => {
      const r = hero.getBoundingClientRect();
      target = Math.max(0,Math.min(1,(e.clientX-r.left)/r.width));
    }, {passive:true});
    video.src = '/static/hero-wind.mp4';
    requestAnimationFrame(tick);
  } catch (_) { /* The static transparent hills remain visible. */ }
})();

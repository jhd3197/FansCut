// All positions in a 960 x 408 safe frame. The same clock drives preview and export.
export function createCards(svg) {
  const d = new DOMParser().parseFromString(svg, 'image/svg+xml').querySelector('path').getAttribute('d');
  const brand = new Path2D(d);
  // The first two contours in logo-white.svg are the detached tile and the frame.
  const [tile, frame] = d.match(/M[^M]+/g).map(part => new Path2D(part));
  const white = '#f6fbff', sky = '#53d6ff', ink = '#271c19', red = '#cf3b21';
  const { PI, sin, cos, exp, max, min, floor } = Math;
  const tau = 2 * PI;
  const clamp = p => min(1, max(0, p));
  const ease = p => clamp(p) ** 2 * (3 - 2 * clamp(p));
  let seed = 3197;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const stars = Array.from({ length: 1550 }, () => [random()*1000, random()*360, random(), random()]);
  const noise = Float32Array.from({length: 65536}, () => random());
  let c;

  function gradient(g, ...colors) {
    colors.forEach((color, i) => g.addColorStop(i / (colors.length - 1), color));
    return g;
  }

  function rect(x, y, w, h, color) {
    c.fillStyle = color;
    c.fillRect(x, y, w, h);
  }

  function disc(x, y, r, fill, stroke, width = 1) {
    c.beginPath();
    c.arc(x, y, r, 0, tau);
    if (fill) { c.fillStyle = fill; c.fill(); }
    if (stroke) { c.strokeStyle = stroke; c.lineWidth = width; c.stroke(); }
  }

  function glow(x, y, w, h, color) {
    c.save();
    c.translate(x, y);
    c.scale(w, h);
    disc(0, 0, 1, gradient(c.createRadialGradient(0, 0, 0, 0, 0, 1), color, color.slice(0, 7) + '00'));
    c.restore();
  }

  function logo(x, y, w, fill) {
    c.save();
    c.translate(x, y);
    c.scale(w / 1988, w / 1988);
    c.fillStyle = fill;
    c.fill(brand, 'evenodd');
    c.restore();
  }

  function type(text, x, baseline, font, color, tracking = 0, align = 'left') {
    c.fillStyle = color;
    c.textAlign = align;
    c.font = font;
    c.letterSpacing = tracking + 'px';
    c.fillText(text, x, baseline);
  }

  // Break long names close to the middle, then scale both lines together.
  function title(text, x, center, size, width, color, align = 'left') {
    const font = s => '600 ' + s + 'px Outfit';
    c.font = font(size);
    c.letterSpacing = '0px';
    const measure = s => c.measureText(s).width;
    let lines = [text], longest = measure(text);
    if (longest > width * 1.18) {
      for (const m of text.matchAll(/ /g)) {
        const pair = [text.slice(0, m.index), text.slice(m.index+1)];
        const w = max(...pair.map(measure));
        if (w < longest) { lines = pair; longest = w; }
      }
    }
    const s = size * min(1, width / longest, lines.length > 1 ? 40 / size : 1);
    lines.forEach((line, i) => type(line, x, center + s * (.34 + (i - (lines.length-1)/2)*1.06),
      font(s), color, -s*.022, align));
  }

  function slipstream(t, name, n) {
    rect(0, 0, 960, 408, gradient(c.createLinearGradient(0, 400, 910, 0),
      '#041017', '#052133', '#003a69', '#008ad6'));
    glow(830, 385, 460, 365, '#0058fac0');
    const enter = 1 - (1 - clamp(t / 1.15)) ** 4;
    const x = 718 + 160*(1-enter) + 6*cos(.52*t);
    const y = 209 + 5*sin(.71*t);
    // Staggered copies of the actual mark recede towards the edge of the screen.
    for (let i = 24; i >= 0; i--) {
      const z = i + .21*sin(.95*t + i*.49)*min(i, 1);
      c.save();
      c.translate(x + z*22, y - z*13);
      const s = .562 + z*.009;
      c.scale(s, s);
      c.translate(-273, -220);
      if (i === 0) {
        rect(60, 77, 383, 311, gradient(c.createLinearGradient(0, 77, 0, 388),
          '#00294d', '#001830'));
        c.shadowColor = '#00102695'; c.shadowBlur = 55; c.shadowOffsetY = 18;
        c.fillStyle = gradient(c.createLinearGradient(180, 0, 300, 440),
          '#ddffff', '#67e4ff', '#00aeef');
      } else {
        const wave = .5 + .5*cos(.6*i - t*1.8);
        c.fillStyle = gradient(c.createLinearGradient(0, 0, 230, 400),
          '#046091', '#003362', '#001736');
        c.strokeStyle = 'rgba(55,206,255,' + (.3 + wave*.65) + ')';
        c.lineWidth = 2.6;
        c.stroke(frame);
        c.stroke(tile);
      }
      c.fill(frame);
      c.translate(4*(1-enter), -60*(1-enter) - 4*sin(1.5*t));
      c.fill(tile);
      c.restore();
    }
    type(n, x-14, y+50, '670 116px Outfit', white, -4, 'center');
    logo(77, 62, 110, white);
    type('Intermission', 74, 181, '760 73px Outfit', white, -1.9);
    for (let i = 0; i < 48; i++) {
      c.save();
      c.translate(78+i*8.3, 212);
      c.transform(1, 0, -.23, 1, 0, 0);
      rect(0, 0, 5.6, 10, '#21516a');
      rect(0, 0, 5.6 * clamp(48-t*4-i), 10, sky);
      c.restore();
    }
    type('UP NEXT', 77, 275, '500 14px Mono', sky, 2.6);
    title(name, 77, 321, 32, 448, white);
  }

  // Bilinear value noise, sampled at several scales to give the planet a cloud layer.
  function field(x, y) {
    const i = floor(x), j = floor(y), u = ease(x-i), v = ease(y-j);
    const p = (i + 256*j) & 65535;
    return (1-v)*(noise[p]*(1-u) + noise[(p+1)&65535]*u) +
      v*(noise[(p+256)&65535]*(1-u) + noise[(p+257)&65535]*u);
  }

  let planet;
  function makePlanet() {
    const layer = document.createElement('canvas');
    layer.width = 1920; layer.height = 816;
    const ctx = layer.getContext('2d'), img = ctx.createImageData(1920, 816);
    for (let i = 0; i < img.data.length; i += 4) {
      const x = (i/4 % 1920)/2, y = floor(i/7680)/2;
      const h = y - 301 - (x-480)**2 / 3110;
      const u = x/65, v = Math.sqrt(max(0, h))*.8;
      const clouds = .5*field(u, v) + .25*field(2*u, 2*v) + .14*field(5*u, 5*v)
        + .08*field(13*u, 13*v) + .06*field(32*u, 32*v);
      const sun = exp(-(((x-625)/193)**2));
      const glow = (.3 + sun*.87) * (h < 0 ? exp(h/35) + exp(h/6)
        : (.09 + clouds**3*3.2)*exp(-h/32));
      const edge = exp(-Math.abs(h)/1.15) * (.45+sun);
      const grain = random()*3;
      const sky = max(0, 1-h/85);
      img.data[i] = 2 + 42*glow + 177*edge + grain;
      img.data[i+1] = 5 + 3*sky + 141*glow + 226*edge + grain;
      img.data[i+2] = 12 + 6*sky + 232*glow + 234*edge + grain;
      img.data[i+3] = 255;
    }
    ctx.putImageData(img, 0, 0);
    return layer;
  }

  function orbit(t, name, n) {
    planet ??= makePlanet();
    const dy = 7 - t*1.18;
    rect(0, 0, 960, 408, '#02122a');
    c.drawImage(planet, 0, dy-8, 960, 426);
    c.save();
    c.globalCompositeOperation = 'lighter';
    for (const [a,b,r,k] of stars) {
      const x = a - 20 - t*(.4 + k), y = b + dy*.5;
      if (y > 302 + (x-480)**2/3110) continue;
      c.globalAlpha = (.42+.24*sin(a+t*1.25))*r*(.25 + .75*clamp(Math.abs(x-480)/370));
      rect(x, y, .42+r, .42+r, '#c5e8ff');
    }
    c.globalAlpha = 1;
    const sunX = 608 + 2*t, sunY = 306 + (sunX-480)**2 / 2980 + dy;
    glow(sunX, sunY, 135, 40, '#f6904455');
    glow(sunX, sunY, 98, 3, '#ffaa55bc');
    glow(sunX, sunY, 21, 17, '#ffdb85ee');
    glow(sunX, sunY, 8, 8, '#fffbe8');
    c.restore();
    logo(430, 52, 100, white);
    type('INTERMISSION', 483, 128, '500 14px Mono', '#99dcff', 5.6, 'center');
    rect(313, 123, 51, .8, '#6fbde399');
    rect(596, 123, 51, .8, '#6fbde399');
    title(name, 480, 189, 48, 805, white, 'center');
    type('UP NEXT IN', 492, 258, '500 13px Mono', '#afd5ea', 2, 'right');
    type('00:' + n, 508, 259, '500 18px Mono', white, 1);
  }

  function leader(t, name, n) {
    const x = 710, y = 204;
    rect(0, 0, 960, 408, '#f6deb1');
    rect(496, 0, 428, 408, red);
    c.save();
    c.beginPath();
    c.rect(496, 0, 428, 408);
    c.clip();
    c.beginPath();
    c.moveTo(x, y);
    c.arc(x, y, 345, -PI/2, tau*(t%1)-PI/2);
    c.fillStyle = '#9a211bab'; c.fill();
    c.restore();
    rect(x-1, 0, 2, 408, ink);
    rect(496, y-1, 428, 2, ink);
    for (const r of [149, 159]) disc(x, y, r, null, '#ffedc9', 2.5);
    type(String(Number(n)), x, 277, '700 182px Oswald', '#ffedc9', -4, 'center');
    rect(0, 0, 36, 408, ink);
    rect(924, 0, 36, 408, ink);
    for (let j = -1; j < 12; j++) {
      for (const a of [10, 934]) {
        c.beginPath();
        c.roundRect(a, j*38+t*38%38, 16, 24, 3);
        c.fillStyle = '#e7bc8e'; c.fill();
      }
    }
    logo(80, 54, 109, ink);
    rect(80, 102, 371, 2, ink);
    type('INTERMISSION', 77, 189, '700 66px Oswald', ink, -.8);
    rect(80, 216, 371, 5, ink);
    rect(80, 225, 371, 1.5, ink);
    type('UP NEXT', 80, 271, '500 15px Mono', red, 2.6);
    title(name, 80, 314, 30, 373, ink);
    // Subtle film stock grain, gate scratches and dust.
    const f = floor(t*12);
    for (let j = 0; j < 72; j++) {
      const p = (f*211+j*3)%65532;
      rect(noise[p]*960, noise[p+1]*408, noise[p+2]*2, 1.6, '#28120651');
    }
    rect(863+sin(t*8)*1.3, 0, .7, 408, '#ffedc950');
    rect(129+sin(t*2), 0, .6, 408, '#41261022');
    rect(0, 0, 960, 408, gradient(c.createRadialGradient(480,204,140,480,204,550),
      '#4c1d0800', '#4c1d083e'));
  }

  // Fantasy scenes share a seeded sky and cached, full-resolution scenery.
  const layers = new Map();
  function scenery(key, paint) {
    if (!layers.has(key)) {
      const canvas = document.createElement('canvas');
      canvas.width = 1920; canvas.height = 816;
      const screen = c;
      c = canvas.getContext('2d');
      c.scale(2, 2);
      paint();
      c = screen;
      layers.set(key, canvas);
    }
    c.drawImage(layers.get(key), 0, 0, 960, 408);
  }

  function path(points, color, width = 1, closed = false, fill = null) {
    c.beginPath();
    for (const [x,y] of points) c.lineTo(x,y);
    if (closed) c.closePath();
    if (fill) { c.fillStyle = fill; c.fill(); }
    if (color) { c.lineWidth = width; c.strokeStyle = color; c.stroke(); }
  }

  function spark(x, y, r, fill) {
    c.save();
    c.translate(x, y);
    c.scale(r, r);
    c.fillStyle = fill;
    c.fill(new Path2D('M0 -1 Q.06 -.08 .78 0 Q.06 .08 0 1 Q-.06 .08 -.78 0 Q-.06 -.08 0 -1'));
    c.restore();
  }

  function spellbound(t, name, n) {
    const gold = '#f7cf85', pearl = '#fff5d8', brass = '#b9824a';
    scenery('velvet', () => {
      rect(0,0,960,408,'#100a21');
      glow(735,195,490,340,'#4f268e');
      glow(21,410,490,230,'#351348');
      // Wisps of ink and stardust.
      for (const [x,y,r,k] of stars) {
        const b = 233 + 85*cos(x*.006) + 180*(k-.5);
        glow(x, b, 10+r*62, 8+k*24, r>.64 ? '#cf8dff08' : '#0c082612');
        rect(x,y*1.15,r*1.25,r*1.25,'#ffedc171');
      }
      glow(270,200,280,193,'#11091eb0');
      for (const x of [0,960]) for (const y of [0,408]) {
        c.save();
        c.translate(x,y); c.scale(x?-1:1,y?-1:1);
        path([[19,100],[19,52],[52,19],[169,19]],brass,.7);
        path([[29,85],[29,29],[85,29]],gold,.6);
        spark(29,29,9,gold);
        disc(19,100,1.6,gold); disc(169,19,1.6,gold);
        c.restore();
      }
    });
    for (const [x,y,r,k] of stars.slice(0,145)) {
      const intensity = (.55+.45*sin(5*r+t*2)) * k;
      const h = (y + 480 - t*(3+6*k)) % 435;
      const fade = max(ease((Math.abs(x-278)-180)/60),ease((Math.abs(h-198)-124)/44));
      spark(x+5*sin(t*r),h,(1+5*intensity)*fade,pearl);
    }
    c.save();
    c.translate(704,204);
    const scale = .85+.15*ease(t/1.3);
    c.scale(scale,scale);
    const metal = gradient(c.createLinearGradient(-138,-135,143,127),
      '#986024','#ffe59b','#c18a48','#fff0b8','#cc8749');
    disc(0,0,159,'#180e33dc',metal,1);
    for (const radius of [151,148,119,115,77,72]) disc(0,0,radius,null,metal,.8);
    c.save();
    c.rotate(t*.09);
    for (let i=0; i<120; i++) {
      c.rotate(tau/120);
      rect(-.5,152,1,i%5===0?7:3,metal);
    }
    // Interlaced squares and orbiting diamonds.
    for (let i=0; i<12; i++) {
      c.rotate(PI/6);
      if (i<3) path([[0,-114],[114,0],[0,114],[-114,0]],metal,.9,true);
      path([[0,-114],[6,-100],[0,-86],[-6,-100]],gold,.8,true,'#532a80');
      disc(0,-100,1.8,pearl);
    }
    c.restore();
    c.save();
    c.rotate(-t*.13);
    for (let i=0; i<36; i++) {
      c.rotate(tau/36);
      // A small alphabet of invented geometric glyphs.
      const h = -134;
      path([[-5,h+6],[0,h-7],[5,h+6]],metal,1.2);
      if (i%2) path([[-6,h],[6,h]],gold,1);
      if (i%3) path([[0,h-3],[0,h+6]],gold,1);
      if (i%4) disc(0,h+6,1.5,gold);
      if (i%5<2) path([[-6,h-6],[0,h],[6,h-6]],gold,1);
    }
    c.restore();
    for (let i=0; i<12; i++) {
      const active = i < Number(n);
      c.save(); c.rotate(i*PI/6);
      if (active) glow(0,-159,18,18,'#ffba5399');
      path([[0,-172],[7,-159],[0,-146],[-7,-159]],gold,1,true,active?'#e8a343':'#271639');
      if (active) spark(0,-159,10,pearl);
      c.restore();
    }
    glow(0,0,74,74,'#8849e09c');
    type(n,0,22,'70px Georgia, serif',pearl,0,'center');
    for (const y of [-48,48]) spark(0,y,9,gold);
    // One turn of the comet traces the full countdown.
    for (let i=0;i<90;i++) {
      const a = -tau*(t/12-i/650)-PI/2, x=177*cos(a), y=177*sin(a);
      disc(x,y,1.75*(1-i/90),pearl);
      if (!i) { glow(x,y,28,28,'#ffae36cf'); spark(x,y,16,pearl); }
    }
    c.restore();
    const x = 277;
    logo(x-53,65,106,gold);
    const foil = gradient(c.createLinearGradient(0,135,0,182),pearl,'#ffe4a7','#d89249');
    type('INTERMISSION',x,175,'46px Georgia, serif',foil,2,'center');
    for (const s of [-1,1]) {
      path([[x+s*14,207],[x+s*157,207]],gold,.8);
      disc(x+s*157,207,1.8,gold);
      spark(x+s*27,207,4,gold);
    }
    spark(x,207,12,pearl);
    type('UP NEXT',x+2,264,'500 13px Mono',gold,4,'center');
    title(name,x,310,32,408,pearl,'center');
  }

  // A fixed seed per landscape keeps branches and leaves stable while scrubbing.
  function makeRandom(seed) {
    return () => (seed = seed * 16807 % 2147483647) / 2147483647;
  }

  function grove() {
    const rand = makeRandom(695);
    const mist = gradient(c.createLinearGradient(0,0,0,305),
      '#011329','#022c40','#005465','#138b89','#83efc7');
    rect(0,0,960,408,mist);
    for (const [x,y,r] of stars.slice(0,600)) rect(x,y,r,r,'#d9fff599');
    for (let j=0; j<4; j++) {
      const color = ['#217477','#115467','#083748','#052535'][j];
      for (let x=-8; x<980; x+=5+rand()*12) {
        const edge = (Math.abs(x-480)/460)**1.5;
        const base = 311 - edge*(54-9*j);
        const h = (46-j*10 + edge*(130+j*31))*(.35+rand()*.9);
        const top = base-h;
        rect(x,top,h*.016,h,color);
        for (let k=1; k<23; k++) {
          const y = top + h*k/24, w = h*k/170;
          path([[x,y-h*.115],[x-w*(rand()*.6+.5),y],[x,y-h*.017],
            [x+w*(rand()*.6+.5),y+h*.013]],null,0,true,color);
        }
      }
      glow(480,306,615,103-j*9,'#74e5c487');
    }
    glow(480,296,278,72,'#9cfce8bb');
    for (let i=0; i<65; i++) {
      glow(rand()*960,268+rand()*33,37+rand()*195,1+rand()*6,'#ecffdf24');
    }
    // Silhouetted banks, with rooted trunks and hanging sprays of leaves.
    for (const side of [-1,1]) {
      c.save();
      c.translate(side===1 ? 0 : 960,0);
      c.scale(side,1);
      for (let j=0;j<3;j++) {
        const fill = ['#083541','#052232','#021521'][j];
        const bank = x => 300 - (1-x/410)**2*(66-j*6) + 4*sin(9*j + x*.046)+rand()*3+j*4;
        const end = 400 - j*52;
        const land = [];
        for (let x=0;x<=end;x++) {
          const y = bank(x);
          land.push([x,y]);
          if (rand()<.5) path([[x,y+5],[x-4+rand()*8,y-rand()*17],[x+2,y+3]],null,0,true,fill);
        }
        path([...land,[end,314],[0,314]],null,0,true,fill);
        const x = 156-j*63+rand()*14, y = bank(x);
        c.save();
        c.translate(x,y);
        c.scale(1+j*.37,1);
        c.fillStyle = fill;
        c.fill(new Path2D('M-50 10 Q-12 -14 -14 -64 Q-25 -152 -6 -213 L-31 -336 L4 -323 L7 -231 Q32 -265 113 -275 Q24 -249 10 -200 Q-6 -135 14 -56 Q18 -10 60 11 Q0 2 -50 10'));
        c.restore();
        for (let k=0;k<68;k++) {
          const a = x+rand()*158;
          const b = 19 + 58*rand() - (a-x)*.38;
          const length = 6 + rand()*86;
          path([[a,b-108],[a,b+length]],fill,rand()*1.6);
          for (let q=-64;q<length;q+=3) {
            const w = (rand()+.2)*(length-q)*.18;
            disc(a+(rand()-.5)*w*2,b+q,rand()*w*.6,fill);
          }
        }
      }
      c.restore();
    }
    // The crescent is cut out of a single path, keeping the sky visible through it.
    glow(480,68,79,75,'#f4ef9c59');
    c.save(); c.translate(480,68); c.rotate(-.52);
    c.fillStyle = '#fffbd2';
    c.fill(new Path2D('M-24 -3 A24.2 24.2 0 0 0 24 -3 Q0 27 -24 -3'));
    c.restore();
    spark(484,59,9,'#fffbd2');
  }

  let reflection;
  function firefly(t, name, n) {
    scenery('grove',grove);
    c.save();
    c.globalCompositeOperation = 'lighter';
    for (const [a,b,r,k] of stars.slice(0,190)) {
      const x = a + 20*sin(t*r+b);
      const y = 65 + b*.62 + 16*cos(t*.9+a);
      const light = .5+.5*cos(k*20 + t*(.9+r));
      const v = max(ease((Math.abs(x-480)-245)/120),ease((y-256)/30));
      c.globalAlpha = v*(.18+.76*light);
      const size = .55 + r*r*2;
      glow(x,y,size*6,size*6,'#eea83183');
      disc(x,y,size*.78,'#ffed8f');
      if (r>.88) spark(x,y,size*2.8,'#ffeda3');
    }
    c.restore();
    // Reflect this frame in narrow moving strips, with longer ripples near camera.
    if (!reflection) {
      reflection = document.createElement('canvas');
      reflection.width = 1920; reflection.height = 600;
    }
    reflection.getContext('2d').drawImage(c.canvas,0,0);
    rect(0,300,960,108,'#021521');
    for (let i=0;i<108;i++) {
      const dx = (2 + i*.11)*sin(12*noise[i]+t*2.7) + 4*sin(i*.4+t*1.8);
      const sy = 300-i*1.41 + sin(i*2.6+t*2)*i*.08;
      c.drawImage(reflection, 0, min(sy,299)*2, 1920, 2, dx,300+i,960,1);
    }
    rect(0,300,960,108,gradient(c.createLinearGradient(0,300,0,408),'#00162755','#01111ffb'));
    for (let i=0;i<110;i++) {
      const x = stars[i][0], y = 300 + stars[i][1]*.29;
      rect(x+sin(y+t)*5,y,5+stars[i][2]*32,.7,'#7ceaef39');
    }
    type('INTERMISSION',482,135,'500 14px Mono','#ffeab0',4.6,'center');
    c.save();
    c.shadowColor='#002c35'; c.shadowBlur=16;
    title(name,480,188,42,535,'#fffbea','center');
    c.restore();
    type('UP NEXT IN   00:'+n,481,261,'500 15px Mono','#03212b',1.6,'center');
    logo(430,349,100,'#ecfff8');
  }

  function citadel() {
    const rand = makeRandom(215);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,350),
      '#69122a','#cb3722','#ff8439','#ffc162'));
    glow(683,178,347,306,'#ffb045');
    disc(691,174,129,gradient(c.createLinearGradient(0,47,0,301),
      '#fff7b3','#ffdb70','#ff913b'));
    for (let i=0;i<280;i++) {
      const y = rand()*300;
      glow(rand()*960, y, 10+rand()*157, 1+rand()*7, y<130?'#ffbf651c':'#d7432227');
    }
    // Ridge lines at progressively closer distances.
    const palette = ['#d34e2d','#ac3027','#77202a','#4c1223','#2c0e1b'];
    for (let i=0;i<5;i++) {
      const ridge = [];
      for (let x=0; x<=960; x++) {
        const y = 250+i*33 - Math.abs(680-x)*.23 + 36*field(x/55,i*15)
          + 18*field(x/17,i*10) + rand()*4 - 85*field(x/120+52,i*2);
        ridge.push([x,y]);
      }
      path([...ridge,[960,408],[0,408]],null,0,true,palette[i]);
      for (const [x,y] of ridge) {
        if (rand()<.18) path([[x,y+1],[x-8-rand()*38,y+18+rand()*53]],'#ffaf541a',rand()*2);
      }
      if (i===2) {
        glow(710,278,306,33,'#ffb05596');
        const stone = '#431321';
        for (const [x,w,h] of [[778,10,46],[795,14,61],[813,17,87],[832,11,50],[847,14,70],[866,8,43]]) {
          const y = 281-h;
          rect(x-w/2,y,w,h,stone);
          path([[x-w*.75,y],[x,y-w*1.95],[x+w*.75,y]],null,0,true,stone);
          rect(x-.55,y-w*1.95-8,1.1,13,stone);
          for (let j=7;j<h-6;j+=11) {
            rect(x-w*.28,y+j,1.8,4,'#ffba47');
            if (rand()>.4) rect(x+2,y+j,1.4,4,'#d08839');
          }
        }
        rect(763,252,118,30,stone);
        for (let x=762;x<879;x+=8) rect(x,248,5,5,stone);
        path([[694,327],[762,275],[807,269],[883,268],[960,198],[960,357]],null,0,true,stone);
      }
    }
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,595,0),
      '#180916fa','#230817ee','#270815da','#330912ad','#480d1000'));
    rect(0,260,960,148,gradient(c.createLinearGradient(0,260,0,408),'#16061400','#160614da'));
  }

  function dragon(t) {
    const beat = 2.65*t, lift = cos(beat-.18), color = '#260d1b';
    c.save();
    c.translate(593 + t*17, 147 - 11*sin(t*.62) - 29*ease((t-5)/4) - 4*sin(beat));
    c.scale(.82+.14*sin(t*.27),.82+.14*sin(t*.27));
    // The leading joint and the flexible tips follow different phases.
    function wing(far) {
      c.save();
      if (far) { c.translate(8,-4); c.scale(.76,.89); c.transform(1,0,-.45,1,0,0); }
      const a = 20 + 47*lift, b = 11+73*cos(beat-.56);
      const fold = clamp((b+22)/49)*2-1;
      c.beginPath();
      c.moveTo(7,1);
      c.quadraticCurveTo(-2,-a*.5, -23,-a);
      c.lineTo(-19,-a-9*fold);
      c.lineTo(-28,-a-3*fold);
      c.quadraticCurveTo(-68,-b-19*fold,-112,-b-7*fold);
      c.quadraticCurveTo(-84,-b+fold,-94,-b+20*fold);
      c.quadraticCurveTo(-63,-b+17*fold,-73,-b*.6+21*fold);
      c.quadraticCurveTo(-43,-b*.56+12*fold,-52,-b*.3+25*fold);
      c.quadraticCurveTo(-38,3,-10,8);
      c.closePath();
      c.fillStyle=far?'#762124':color; c.fill();
      if (!far) {
        for (const [x,y] of [[-93,19*fold-b],[-72,20*fold-b*.6],[-51,24*fold-b*.3]]) {
          path([[-25,-a+3*fold],[x,y],[-35,-a*.79]],null,0,true,'#7d2525');
        }
      }
      c.restore();
    }
    wing(true);
    // Whip-like tail, with a travelling bend and tapered cross section.
    const upper=[], lower=[];
    for (let i=0;i<=110;i++) {
      const v=i/110, y=5+v*(19+13*sin(v*6-2*t))+sin(5*v)*9;
      upper.push([-8-i,y-9*(1-v)]);
      lower.push([-8-i,y+8*(1-v)]);
    }
    path(upper.concat(lower.reverse()),null,0,true,color);
    c.fillStyle = color;
    c.fill(new Path2D('M-37 7 Q-5 -25 29 -11 Q45 -7 55 -21 L46 -27 L61 -24 L53 -32 L68 -25 L76 -23 L78 -19 L88 -16 L85 -12 L73 -13 L81 -8 L68 -10 Q56 -11 44 -2 Q31 1 21 9 L14 13 L10 21 L18 25 L7 25 L5 16 L11 11 L-9 12 L-24 21 L-21 29 L-32 27 L-30 18 L-21 9 Z'));
    for (let x=18;x<55;x+=6) {
      const y=-9 - .021*(x-32)**2;
      path([[x,y+3],[x-6,y-7],[x+5,y+3]],null,0,true,color);
    }
    disc(73,-20,1.1,'#ffa638');
    wing(false);
    c.restore();
  }

  function dragonfire(t, name, n) {
    scenery('citadel',citadel);
    dragon(t);
    for (const [x,y,r,k] of stars.slice(0,188)) {
      const px = (x + 19*t*k)%960, py = 428 - (y*.56 + t*(13+25*r))%435;
      if (px < 495 && py<360 || py<218) continue;
      glow(px,py,6*k,6*k,'#ff620042');
      path([[px,py],[px+2*r,py-4*r]],'#ffb74f',k*1.6);
    }
    const parchment = '#ffe6b0';
    logo(68,56,103,parchment);
    type('INTERMISSION',66,180,'700 71px Oswald',parchment,-1);
    rect(69,208,391,1,'#d7814c');
    rect(69,206,391*(1-t/12),4,'#ffab52');
    glow(69+391*(1-t/12),208,22,10,'#ff8a21ed');
    spark(69+391*(1-t/12),208,8,parchment);
    type('UP NEXT IN   00:'+n,69,264,'500 15px Mono','#ffae66',2);
    title(name,69,319,33,425,'#fff5de');
  }

  function arc(radius, from, to, width, color) {
    c.beginPath();
    c.arc(0,0,radius,from,to);
    c.lineWidth=width; c.strokeStyle=color; c.stroke();
  }

  function jumpgate(t, name, n) {
    rect(0,0,960,408,'#010712');
    c.save();
    c.translate(707,204);
    glow(0,0,560,412,'#033474');
    glow(0,0,255,235,'#048ace');
    // Project successive shells of stars out from the gate.
    for (const [x,y,r,k] of stars.slice(0,990)) {
      const phase = (k + t*(.2+.4*r))%1;
      const z = 32 + 31/(1.04-phase);
      const a = y + .024*t;
      const head = z + z*phase**3*(.32+r);
      path([[cos(a)*z,sin(a)*z],[cos(a)*head,sin(a)*head]],
        x<80 ? '#ffb342ba' : r<.7 ? '#41a7f485' : '#caf9ffca', .3+phase*r);
    }
    for (let j=0;j<3;j++) {
      const p = ((j+t*.52)%3)/3;
      c.globalAlpha = .68*sin(PI*p);
      disc(0,0,65+85*p*p,null,'#78f8ff',1.4);
    }
    c.globalAlpha=1;
    disc(0,0,110,gradient(c.createRadialGradient(0,0,45,0,0,110),'#020b20','#012458eb','#047fe322'));
    disc(0,0,151,null,'#020f26',32);
    c.save();
    c.rotate(t*.092);
    for (let i=0;i<24;i++) {
      c.rotate(tau/24);
      arc(151,0,.248,25,'#284561');
      arc(149,0,.235,19,'#09182f');
      arc(143,0,.25,3,i%3?'#49dfff':'#ff8d37');
      arc(155,.06,.17,2,'#517694');
      if (i%3===0) {
        rect(152,0,28,21,'#061426');
        rect(169,2,9,16,'#274460');
        rect(171,5,2,10,'#ffab3a');
        glow(172,10,16,17,'#f7631277');
      }
    }
    c.restore();
    disc(0,0,134,null,'#c8ffff',2);
    for (const s of [-1,1]) {
      glow(135*s,0,123,3,'#89faffed');
      glow(135*s,0,44,30,'#21e5ffbf');
      glow(135*s,0,13,12,'#ffffff');
    }
    for (let i=0;i<60;i++) {
      const a = i*tau/60-PI/2;
      arc(108,a,a+.069, i%5 ? 3 : 7, i<60-t*5 ? '#ffb458' : '#12518e');
    }
    type(n,0,31,'500 96px Mono','#ecfdff',-5,'center');
    c.restore();
    rect(0,0,552,408,gradient(c.createLinearGradient(0,0,552,0),
      '#020713fa','#020919f2','#020b1cec','#03132b00'));
    logo(65,57,111,white);
    type('INTERMISSION',65,187,'690 50px Outfit',white,2);
    for (const i of [0,1,2]) {
      const x=69+i*14;
      path([[x,211],[x+7,218],[x,225]],'#ffb458',3.3);
    }
    rect(125,217,311,1,'#5b879e');
    type('UP NEXT',66,278,'500 14px Mono','#ffb458',3.5);
    title(name,65,323,32,425,white);
  }

  function skyline() {
    const rand = makeRandom(912);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,390),
      '#10092c','#742370','#fc4274','#0b334d'));
    glow(627,176,326,202,'#ff8164');
    disc(623,170,101,'#ffb68a');
    for (let i=0;i<15;i++) rect(515,134+10*i,220,1+i*.46,'#fe5a79');
    for (let layer=0;layer<4;layer++) {
      for (let x=-60;x<970;) {
        const w = (20+rand()*44)*(1+layer*.46);
        const y = 163+layer*68-rand()*127 + 105*cos((x-610)/127);
        const dark = ['#6f275d','#331e50','#1b1639','#0a1029'][layer];
        const hue = rand()<.5 ? '#65ffff' : '#ff4ba7';
        rect(x,y,w,420,dark);
        rect(x+w*.38,y-8,w*.39,10,dark);
        rect(x+w*.4,y-41,1.3,35,dark);
        disc(x+w*.4,y-41,1,'#ff7085');
        rect(x,y,w*.2,420,'#010a2168');
        for (let u=x+5;u<x+w-5;u+=7) for (let v=y+6;v<408;v+=7) {
          if (rand()>.5) rect(u,v,4,rand()*3,hue+(rand()>.8?'cd':'56'));
        }
        if (rand()<.61) {
          rect(x+2,y+5,2,80,hue);
          glow(x+3,y+45,13,69,hue+'72');
        } else rect(x,y,w,2,hue);
        x+=w+rand()*5;
      }
    }
    // Giant neon display mounted to the side of the nearest tower.
    rect(730,0,160,408,'#09091f');
    for (let x=743;x<890;x+=14) rect(x,0,4,408,'#2a1947');
    for (let y=24;y<408;y+=46) rect(733,y,153,3,'#0a081c');
    rect(750,0,3,408,'#36faff');
    rect(869,0,3,408,'#ec3099');
    rect(670,80,185,231,'#10091f');
    rect(680,90,165,211,'#de268f');
    rect(683,93,159,205,'#230e35');
    for (let i=0;i<29;i++) rect(692+i*5,105,2,5+i%3*3,'#e54aa2');
    for (let y=0;y<408;y+=3) rect(0,y,960,1,'#0b001a23');
    rect(0,0,616,408,gradient(c.createLinearGradient(0,0,616,0),
      '#05061bfa','#07061cf7','#0c0623eb','#1c073190','#10041b00'));
    rect(0,290,960,118,gradient(c.createLinearGradient(0,290,0,408),'#07081e00','#08051b'));
  }

  function neon(t, name, n) {
    scenery('skyline',skyline);
    const pink='#ff42bb', ice='#5cfaff';
    c.save();
    c.shadowColor=pink; c.shadowBlur=22;
    type(n,761,244,'700 122px Oswald','#ffe1fc',0,'center');
    c.shadowBlur=8;
    for (let i=0;i<12;i++) rect(693+i*11.65,270,8.5,8,i<Number(n)?pink:'#52174b');
    c.shadowColor=ice;
    logo(64,60,117,ice);
    c.translate(58,196); c.transform(1,0,-.19,1,0,0);
    type('INTERMISSION',-3,2,'700 79px Oswald',ice,-.6);
    c.shadowBlur=0;
    type('INTERMISSION',3,-2,'700 79px Oswald',pink,-.6);
    type('INTERMISSION',0,0,'700 79px Oswald',white,-.6);
    c.restore();
    for (const [x,y,r,k] of stars.slice(0,410)) {
      const px=(x+1500-66*t*(1+r))%1030-35, py=(y*1.3+305*t*(1+r))%455-45;
      path([[px,py],[px-4*k,py+18*k]],px<498?'#dbbafd1a':'#e8e4ff77',r*.85);
    }
    for (let j=0;j<4;j++) {
      const x=(t*(275+j*33)+j*309)%1140-70;
      const y=370+j*6;
      glow(x,y,116,2,j%2?ice:pink);
    }
    type('UP NEXT',66,264,'500 15px Mono',ice,3);
    title(name,65,313,33,456,white);
  }

  function helix(t, name, n) {
    const navy = '#0a2639';
    rect(0,0,960,408,gradient(c.createLinearGradient(282,0,752,408),
      '#f5faf7','#e7f5f4','#bad4de'));
    glow(677,373,203,26,'#18447155');
    // Project a toroidal spring. Each rib follows the local tangent and twists
    // independently. Paint the far side first so the front occludes it.
    const rings=[];
    const center = 697, height = 198 + 5*sin(t);
    const tilt = .43 + .31*sin(t*.57);
    for (let i=0;i<112;i++) {
      const a = tau*i/112+t*.24;
      const phase = 3*a - t*.94;
      const r = 112 + 17*sin(phase);
      const x = r*cos(a), y = r*sin(a), z = 26*cos(phase);
      rings.push({ x:x*cos(tilt)+z*sin(tilt), y, z:z*cos(tilt)-x*sin(tilt), a, phase });
    }
    rings.sort((a,b)=>a.z-b.z);
    for (const rib of rings) {
      const {x,y,z,a,phase} = rib;
      c.save();
      c.translate(center+.92*x,height+.92*y);
      c.scale(.92,.92);
      c.rotate(a + .46*sin(phase));
      const width = 58 + z*.13;
      const h = 8+22*Math.abs(sin(a)*sin(tilt)+.26*cos(phase));
      const chrome = gradient(c.createLinearGradient(-width,0,width,0),
        '#033554','#91bbff','#e7fffb','#5bd0cd','#136782','#172853','#85aeff','#ffffff','#679dac');
      c.beginPath();
      c.ellipse(0,0,width,h,0,0,tau);
      c.fillStyle=chrome; c.fill();
      c.lineWidth=1.3;
      c.strokeStyle=gradient(c.createLinearGradient(0,-h,0,h),'#ffffff','#a9faff','#113153');
      c.stroke();
      c.restore();
    }
    logo(65,53,112,navy);
    type('INTERMISSION',66,150,'500 15px Mono','#186d79',3.5);
    title(name,63,211,43,415,navy);
    type('UP NEXT IN',67,326,'500 15px Mono',navy,1.5);
    type('00:'+n,198,337,'500 48px Mono',navy,-2);
    rect(67,278,372,2,'#bed7d9');
    rect(67,278,372*(1-t/12),2,'#007d87');
    disc(67+372*(1-t/12),279,4,'#007d87');
  }

  // Cut-paper skyline and an agent in profile on a rooftop.
  function silhouette(t, name, n) {
    const coal='#191921', cream='#ffedce';
    rect(0,0,960,408,'#ed5637');
    disc(711,181,154,cream);
    const rand=makeRandom(145);
    for (let j=0;j<3;j++) {
      const fill=['#f29058','#cc4335','#8b2c2f'][j];
      c.save();
      c.translate(-t*(1+j*1.4),0);
      for (let x=402;x<1020;) {
        const w=14+rand()*43;
        const y=175+52*j+rand()*90-65*cos(x*.013+2*j);
        rect(x,y,w,408,fill);
        rect(x+w*.55,y-12,w*.29,13,fill);
        rect(x+w*.7,y-36,1,28,fill);
        for (let i=x+4;i<x+w-3;i+=6) {
          for (let h=y+7;h<332;h+=6) if (rand()<.38) rect(i,h,3,2,'#fff0cb8a');
        }
        x+=w;
      }
      c.restore();
    }
    path([[0,0],[557,0],[445,408],[0,408]],null,0,true,coal);
    path([[441,369],[960,317],[960,408],[430,408]],null,0,true,coal);
    // High collar, lapels, trouser creases and a small sidearm pointed at the ground.
    c.save();
    c.translate(718,347);
    const s=.96+.004*t;
    c.scale(s,s);
    c.fillStyle=coal;
    c.fill(new Path2D(`
      M-19 -219 Q-20 -227 -26 -238 Q-33 -261 -10 -266 Q3 -267 10 -257
      L8 -248 L14 -239 L10 -238 L8 -229 Q8 -226 4 -226 L-4 -226 L-5 -216
      L12 -204 L20 -193 L22 -167 L20 -141 L26 -115 L25 -104
      L19 -101 L15 -107 L9 -141 L6 -156 L3 -137 L10 -114 L6 -112
      L13 -71 L14 -47 L24 -10 L39 -5 L41 0 L6 2 L4 -10 L-5 -43 L-12 -67
      L-17 -93 L-25 -52 L-42 -5 L-36 2 L-67 6 L-66 2 L-59 -4 L-46 -56
      L-43 -78 L-40 -113 L-47 -115 L-39 -144 L-38 -172 L-48 -137
      L-46 -115 L-49 -108 L-56 -109 L-61 -139 L-53 -188 Q-52 -200 -38 -205 Z`));
    c.fillStyle=cream;
    c.fill(new Path2D('M-19 -218 L-6 -219 L2 -203 L2 -185 L-4 -202 L-6 -208 L-8 -204 Z'));
    c.fillStyle='#b43725';
    c.fill(new Path2D('M-28 -207 L-20 -196 L-25 -193 L-7 -167 L-20 -192 L-15 -195 Z M-39 -61 L-53 -12 L-43 -51 Z'));
    c.fillStyle=coal;
    c.fill(new Path2D('M17 -114 L29 -115 L33 -107 L42 -81 L36 -79 L28 -100 L23 -99 L20 -103 Z'));
    c.restore();
    // Small distant birds ride the evening air.
    for (let i=0;i<5;i++) {
      const x=870-13*t+20*i, y=76+13*sin(i*7)+7*cos(t*.6+i);
      const flap=4*sin(4*t+i);
      path([[x-6,y-flap],[x,y],[x+6,y-flap]],coal,1.3);
    }
    logo(63,53,111,cream);
    type('INTERMISSION',61,180,'700 65px Oswald',cream,-1);
    rect(65,207,353,1,'#ed684d');
    type('UP NEXT IN   00:'+n,65,255,'500 15px Mono','#ff9272',1.6);
    title(name,64,308,31,360,cream);
  }

  function brass(t, name, n) {
    c.save();
    c.translate(480,204);
    const ivory='#fff3d4', amber='#e3b470';
    const beam = 176*sin(t*.62);
    const metal=gradient(c.createLinearGradient(-400+beam,128,400+beam,-145),
      '#452916','#f2c287','#694021','#a88042','#fff4c8','#a47839','#fcd991','#55361e');
    rect(-480,-204,960,408,'#090909');
    // Machined bevel, fluted case and fine grooves in the black dial.
    disc(0,0,402,'#121212',metal,5);
    c.save();
    c.rotate(.03*t);
    for (let i=0;i<240;i++) {
      c.rotate(tau/240);
      rect(372,-2,27,4,metal);
      rect(373,2,24,1,'#fde7b55a');
    }
    c.restore();
    for (const [radius,w] of [[372,3],[365,1],[359,6],[354,1],[291,1],[284,2]]) {
      disc(0,0,radius,null,metal,w);
    }
    disc(0,0,282,gradient(c.createRadialGradient(0,0,0,0,0,282),'#17181a','#070809'));
    for (let i=196;i<282;i+=3) disc(0,0,i,null,'#c3c5bb15',.6);
    for (let i=0;i<120;i++) {
      c.save();
      c.rotate(tau*i/120);
      if (i%10===0) {
        // Polished brass indices echo the shape of a cartridge.
        rect(312,-6,28,12,metal);
        rect(338,-7,3,14,metal);
        rect(315,-3,22,1.4,ivory);
        c.beginPath();
        c.moveTo(310,-5);
        c.quadraticCurveTo(285,0,310,5);
        c.fillStyle=metal; c.fill();
      } else {
        rect(i%5===0?319:332,-.7,i%5===0?23:10,1.4,metal);
      }
      c.restore();
    }
    // The two inner hands close around the final second.
    for (const dir of [-1,1]) {
      c.save(); c.scale(dir,1);
      const angle=(t/12-.5)*1.46;
      arc(274,angle,.73,2,amber);
      c.rotate(angle);
      path([[255,0],[280,5],[280,-5]],null,0,true,ivory);
      glow(274,0,23,15,'#ffb5528a');
      c.restore();
    }
    logo(-53,-145,106,amber);
    type('INTERMISSION',3,-67,'500 14px Mono',amber,5,'center');
    title(name,0,-5,39,452,ivory,'center');
    rect(-58,59,116,1,metal);
    type('UP NEXT IN',0,95,'500 12px Mono',amber,2.4,'center');
    type('00:'+n,0,145,'42px Georgia, serif',ivory,1,'center');
    c.restore();
  }

  function caseFile() {
    const paper='#ece4ce', black='#25251f', rand=makeRandom(965);
    rect(0,0,960,408,'#28302c');
    function sheet(x,y,w,h,color) {
      c.save();
      c.shadowBlur=24; c.shadowColor='#120b0399'; c.shadowOffsetY=8;
      rect(x,y,w,h,color); c.restore();
    }
    c.save(); c.translate(20,50); c.rotate(-.046);
    sheet(0,0,872,510,'#b08b51');
    rect(620,-25,190,28,'#b08b51');
    rect(716,-20,77,17,'#a13829');
    c.restore();
    c.save();c.translate(69,29);c.rotate(.036);
    sheet(0,0,725,500,'#d9cda9');
    c.restore();
    sheet(48,38,670,501,paper);
    for (let y=90;y<408;y+=112) {
      disc(69,y,6,'#baa570');disc(69,y+1,5,'#594932');
    }
    logo(101,67,104,black);
    type('FILE   /   FC–12',523,86,'500 14px Mono',black,1,'right');
    rect(99,109,424,2,black);
    type('INTERMISSION',97,181,'700 64px Oswald',black,1);
    rect(99,207,424,1,black);
    for (let i=0;i<4;i++) {
      const y=356+i*16;
      for (let x=101;x<520;x+=7) rect(x,y,3+rand()*3,4+rand()*5,'#4b433f73');
    }
    rect(102,354,148,12,black); rect(331,369,193,12,black);
    rect(102,386,285,12,black);
    // Monochrome surveillance print of the waterfront.
    c.save();
    c.translate(588,67); c.rotate(-.117);
    sheet(0,0,305,229,'#faf7e9');
    c.beginPath(); c.rect(10,10,285,208);c.clip();
    rect(10,10,285,208,gradient(c.createLinearGradient(0,10,0,218),'#60676a','#bec0b1','#fef9e1'));
    for (let j=0;j<2;j++) {
      for (let x=4;x<300;) {
        const w=9+rand()*37, top=40+rand()*76+34*j;
        rect(x,top,w,204,j?'#232626':'#737570');
        rect(x+4,top-14,1,17,'#232626');
        for (let a=x+4;a<x+w;a+=5) for (let b=top+4;b<179;b+=5) {
          if (rand()<.4) rect(a,b,2,2,'#efece0be');
        }
        x+=w+rand()*4;
      }
    }
    rect(10,175,285,45,'#484c4b');
    for (let i=0;i<590;i++) rect(rand()*300,176+rand()*42,rand()*13,1,'#ddd8bc69');
    c.restore();
    c.save();
    c.translate(722,217); c.rotate(.17);
    sheet(0,0,209,141,'#fbf6df');
    rect(9,9,191,123,'#767973');
    for (let i=0;i<10;i++) rect(13+i*6,115,3,i%2?6:9,'#f5f0e2');
    // The sidearm only appears inside the small evidence print.
    c.translate(107,63); c.rotate(-.36);
    c.fillStyle='#1b1f20';
    c.fill(new Path2D('M-66 -17 L-61 -17 L-60 -21 L-53 -21 L-52 -17 L46 -17 L48 -21 L56 -21 L61 -11 L62 2 L54 5 L68 48 L35 48 L21 11 L-2 11 L-9 5 L-9 0 L-46 -1 L-49 -5 L-66 -5 Z M-4 0 L-2 7 L19 7 L15 0 Z'),'evenodd');
    rect(-64,-15,121,2,'#c4c6b6');
    for (let i=0;i<6;i++) rect(31+i*4,-12,1,8,'#7b807e');
    c.restore();
    c.save();c.translate(617,50);c.rotate(-.1);
    rect(0,0,112,24,'#d4c185c9');c.restore();
    for (let i=0;i<34000;i++) rect(rand()*960,rand()*408,rand()*2,1,'#43200913');
    rect(0,0,960,408,gradient(c.createRadialGradient(391,232,135,391,232,647),
      '#4b341000','#2b160b4e'));
  }

  function dossier(t, name, n) {
    scenery('dossier',caseFile);
    type('UP NEXT',101,253,'500 15px Mono','#9a2a20',2);
    title(name,100,299,31,422,'#21231e');
    rect(98,267,434*(1-ease((t-.3)/.8)),64,'#21231e');
    c.save();
    c.translate(638,305); c.rotate(-.139);
    const scale=1+.27*(1-ease((t-.21)/.29));
    c.scale(scale,scale);
    rect(-86,-47,172,94,'#e6dcc3');
    c.strokeStyle='#a42f23';c.lineWidth=3.3;
    c.strokeRect(-81,-42,162,84);
    type('00:'+n,0,17,'500 48px Mono','#a42f23',-1.4,'center');
    c.restore();
    // Reflected light shifts over the papers.
    rect(0,0,960,408,gradient(c.createLinearGradient(t*92-400,0,t*92+50,180),
      '#fffbd900','#fffbd92e','#fffbd900'));
  }

  function chapel() {
    const night='#080a13', rand=makeRandom(160);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,750,400),
      '#070811','#15152a','#292744'));
    glow(715,184,340,354,'#6c779471');
    c.save();
    c.translate(705,0);
    const arch=new Path2D('M-157 351 V201 Q-157 86 0 12 Q157 86 157 201 V351Z');
    for (const [width, color] of [[49,'#0e1021'],[45,'#393650'],[42,'#16162b'],
      [27,'#060913'],[17,'#52546a'],[14,night]]) {
      c.lineWidth=width; c.strokeStyle=color; c.stroke(arch);
    }
    c.save(); c.clip(arch);
    rect(-160,0,320,353,gradient(c.createLinearGradient(0,10,0,350),
      '#172345','#6687b3','#93aac1','#292b49'));
    for (const [x,y,r] of stars.slice(0,500)) rect(x/3-160,y,r,r,'#efffffac');
    glow(0,197,146,132,'#b3deff');
    disc(0,197,48,'#edf6f5');
    for (let i=0;i<800;i++) {
      const a=rand()*tau, r=rand()*44;
      disc(r*cos(a),197+r*sin(a),rand()*4,'#90b1d71b');
    }
    for (let i=0;i<150;i++) {
      const x=rand()*320-160, y=rand()*100+224;
      glow(x,y,rand()*113,rand()*16,'#3641663b');
    }
    // Bare branches, forked in silhouette on both sides of the moon.
    function branch(x,y,length,a,depth) {
      const u=x+length*cos(a), v=y+length*sin(a);
      path([[x,y],[u,v]],'#111629',.39+depth**2*.25);
      if (depth) {
        branch(u,v,length*(.68+rand()*.25),a+rand()*.55-.27,depth-1);
        branch(u,v,length*(.58+rand()*.33),a+(rand()<.5?-1:1)*(.3+rand()*.66),depth-1);
      }
    }
    for (const side of [-1,1]) {
      branch(138*side,354,74,-PI/2-side*.13,6);
      branch(66*side,363,39,-PI/2-side*.22,5);
    }
    // Three lancets and a small quatrefoil in the crown.
    c.strokeStyle=night; c.lineWidth=8;
    c.stroke(new Path2D('M-61 353 V214 Q-61 158 0 113 Q61 158 61 214 V353 M-157 262 Q-157 190 -109 152 Q-61 190 -61 262 M61 262 Q61 190 109 152 Q157 190 157 262'));
    disc(0,78,34,null,night,6);
    for (let i=0;i<4;i++) disc(16*cos(i*PI/2),78+16*sin(i*PI/2),14,null,night,4);
    for (const s of [-1,1]) {
      disc(78*s,114,24,null,night,5);
      path([[s*63,117],[s*78,96],[s*93,117],[s*78,132]],night,3,true);
      path([[s*109,152],[s*109,123]],night,5);
    }
    c.restore();
    for (const side of [-1,1]) {
      const x=side*176;
      rect(x-9,196,18,164,gradient(c.createLinearGradient(x-9,0,x+9,0),
        night,'#47455a',night));
      for (const y of [192,198,326,335]) rect(x-15,y,30,5,'#100f1c');
    }
    c.restore();
    rect(480,347,456,8,'#0b0a13');
    rect(477,355,463,2,'#4d4050');
    rect(482,357,457,51,'#0a0a14');
    rect(0,0,960,408,gradient(c.createRadialGradient(524,184,217,524,184,535),
      '#08060e00','#06050cab'));
  }

  function vespers(t,name,n) {
    scenery('chapel',chapel);
    const ivory='#f8efe1', gold='#d8b488';
    for (let i=0;i<3;i++) {
      const x=561+t*27-i*21, y=188+sin(t*1.1+i)*8+i*8;
      const wing=3.7*sin(t*9+i);
      c.save();
      c.globalAlpha=ease((x-640)/21)*ease((767-x)/20);
      path([[x-8,y-wing],[x-3,y-1],[x,y+1],[x+3,y-1],[x+8,y-wing],
        [x+4,y+1],[x+2,y+1],[x,y+3],[x-3,y+1]],null,0,true,'#111729');
      c.restore();
    }
    for (let i=0;i<14;i++) {
      const x = 545 + ((i*91+t*(4+i*.31))%315);
      glow(x,230+33*sin(i*8),66,5+i*.5,'#d0e6ff22');
    }
    for (const [x,y] of [[546,303],[565,271],[587,311],[811,313],[834,291],[858,258],[878,315]]) {
      const flame=11+1.4*sin(t*5+x)+sin(t*7+x*2);
      glow(x,y,63,79,'#ff80333a');
      rect(x-5,y,10,347-y,gradient(c.createLinearGradient(0,y,0,349),
        '#f6d190','#8a5b45','#382838'));
      glow(x,y-6,20,28,'#ff951bb7');
      c.beginPath();
      c.ellipse(x,y-1-flame*.5,2.4,flame*.56,.14*sin(t*5+x),0,tau);
      c.fillStyle='#fffad2'; c.fill();
      glow(x,357,5,3,'#ffad4d85');
    }
    logo(207,64,106,gold);
    type('Intermission',260,181,'64px Georgia, serif',ivory,0,'center');
    for (const s of [-1,1]) {
      path([[260+s*12,215],[260+s*136,215]],gold,.7);
      path([[260+s*25,215],[260+s*32,212],[260+s*40,215],[260+s*32,218]],gold,.8,true);
    }
    spark(260,215,12,gold);
    type('UP NEXT IN   00:'+n,261,268,'500 14px Mono',gold,1.8,'center');
    title(name,260,317,30,395,ivory,'center');
  }

  function camp() {
    const rand=makeRandom(881), black='#0f0d0f';
    rect(0,0,960,408,black);
    glow(726,234,360,294,'#6e171a');
    disc(711,207,159,gradient(c.createLinearGradient(0,48,0,366),
      '#ff6741','#d42726','#5c0d1b'));
    for (let i=0;i<144;i++) {
      const y=rand()*337;
      glow(480+rand()*480,y,rand()*155,rand()*5,'#3a111933');
    }
    // Rough woodcut firs surround the clearing.
    function pine(x,y,h,fill) {
      rect(x-h*.009,y-h,.018*h,h,fill);
      for (let j=1;j<45;j++) {
        const b=y-h+j*h/49;
        const w=j*h*(.002+.0024*rand());
        for (const s of [-1,1]) {
          path([[x,b-h*.055],[x+w*s,b+h*.036],[x+w*s*.67,b+h*.017],
            [x+w*s*.73,b+h*.044],[x,b]],null,0,true,fill);
        }
      }
    }
    for (let x=420;x<980;x+=6+rand()*11)
      pine(x,296,45+rand()*84+Math.abs(711-x)*.32,'#761721');
    for (let x=435;x<966;x+=12+rand()*20)
      pine(x,303,38+rand()*52+Math.abs(700-x)*.45,'#39101a');
    path([[402,296],[584,266],[760,272],[960,230],[960,408],[401,408]],null,0,true,black);
    rect(630,232,150,48,black);
    path([[610,238],[676,184],[751,188],[795,238]],null,0,true,black);
    rect(731,183,14,25,black);
    path([[622,240],[676,195],[729,239]],'#a72922',2);
    for (let y=241;y<277;y+=5) rect(636,y,82,.8,'#70202283');
    for (const [x,h] of [[481,285],[508,220],[539,253],[562,191],[586,140],
      [814,177],[844,232],[877,282],[909,210],[941,306]]) pine(x,302,h,black);
    for (let x=381;x<980;x+=1.5) {
      const y=277+9*sin(x*.028);
      path([[x,y],[x+rand()*6,y-rand()*15],[x+3,y]],null,0,true,black);
    }
    rect(0,0,550,408,gradient(c.createLinearGradient(424,0,550,0),black,'#0f0d0f00'));
    for (let i=0;i<24000;i++)
      rect(rand()*960,rand()*408,rand()*1.8,rand()*1.3,rand()<.5?'#f7c7a924':'#0b070c49');
  }

  function cutaway(t,name,n) {
    const ivory='#f3e3c9', scarlet='#e83c31';
    scenery('camp',camp);
    const light=.94+.05*sin(3*t);
    glow(676,241,53,45,'#ff4a0e50');
    c.save();
    c.globalAlpha=light;
    rect(663,229,26,22,'#ffae51');
    c.beginPath(); c.rect(663,229,26,22); c.clip();
    const x=651+53*ease((t-3.2)/5.5);
    disc(x,238,3.4,'#351616');
    disc(x,249,8,'#351616');
    c.restore();
    rect(675,229,2,22,'#351616'); rect(663,238,26,2,'#351616');
    logo(64,56,108,ivory);
    // Offset two halves of the lettering along a single blade-thin cut.
    for (const left of [true,false]) {
      c.save();
      path([[313,103],[204,237],[left?0:510,237],[left?0:510,103]],null,0,true);
      c.clip();
      type('INTERMISSION',left?61:64,left?194:198,'700 73px Oswald',ivory,-.4);
      for (const [u,v,r] of stars.slice(0,670)) rect(u*.52,131+v*.21,1+r,r*2,'#150c0ca5');
      c.restore();
    }
    path([[309,110],[217,226],[259,169]],null,0,true,scarlet);
    const p=(t%6)/6;
    glow(309-92*p,110+116*p,12,9,'#ff3f245e');
    type('UP NEXT',66,270,'500 15px Mono','#ff6b53',3);
    title(name,65,315,31,415,ivory);
    type('00:'+n,707,362,'500 51px Mono',ivory,2,'center');
    for (const s of [-1,1]) rect(708+s*119-19,346,38,1.5,scarlet);
    rect(921+sin(t*1.8),0,.55,408,'#f7b9a82c');
    for (let i=0;i<55;i++) {
      const k=floor(t*8)*67+i;
      rect(noise[k]*960,noise[k+64]*408,noise[k+94]*2,1,'#f8e4d155');
    }
  }

  function hallway() {
    const rand=makeRandom(344);
    const shade='#061213', stone='#33544e';
    rect(0,0,960,408,shade);
    rect(0,0,960,408,gradient(c.createRadialGradient(699,214,47,699,214,320),
      '#80a693','#234740','#0d2626','#050e10'));
    // Ceiling, wallpaper and mouldings converge at the back wall.
    path([[501,0],[588,53],[810,53],[897,0]],null,0,true,'#091819');
    for (const side of [1,-1]) {
      c.save();
      c.translate(699,0); c.scale(side,1);
      for (let i=112;i<390;i+=i*.056) {
        rect(i,196-i*1.28,i*.028,2.1*i,'#000c0c2d');
      }
      for (const [y,w] of [[50,3],[61,1],[213,5],[220,1],[269,1],[276,5]]) {
        path([[0,y],[111,y],[350,196+(y-196)*350/111]],shade,w);
      }
      for (let i=112;i<380;i+=i*.24) {
        rect(i,196+i*.22,4,i*.4,shade);
        rect(i+4,196+i*.22,1,i*.4,stone);
      }
      for (const x of [140,221]) {
        const frame=(margin,color)=>{
          const a=x+margin, b=x*1.29-margin;
          path([[a,196-.71*a+margin],[b,196-.71*b+margin],
            [b,196-.13*b-margin],[a,196-.13*a-margin]],null,0,true,color);
        };
        frame(0,'#050e10'); frame(3,'#42584d'); frame(4,'#0b1c1b');
        frame(8,'#455c514d');
      }
      c.restore();
    }
    rect(624,67,150,219,'#0d211f');
    rect(628,71,142,215,'#47635a');
    rect(632,75,134,211,shade);
    rect(0,284,960,124,gradient(c.createLinearGradient(0,284,0,408),'#34554c','#091e1f','#040e11'));
    for (let i=0;i<8000;i++) {
      const x=rand()*960, y=rand()*408;
      rect(x,y,rand()*1.7,1,'#a0c9ad14');
    }
  }

  function threshold(t,name,n) {
    scenery('hallway',hallway);
    // The far edge of the door recedes as the hinge slowly turns.
    const angle=.72+.46*ease(t/12);
    const depth=1/(1+.21*sin(angle)), edge=637+124*cos(angle)*depth;
    const top=196-115*depth, bottom=196+88*depth;
    rect(637,81,124,203,gradient(c.createLinearGradient(0,81,0,284),
      '#739d91','#ceffdf','#fffbe2'));
    path([[637,81],[edge,top],[edge,bottom],[637,284]],'#071713',2,true,'#0b201f');
    for (const [a,b] of [[95,188],[202,268]]) {
      path([[644,a],[edge-6,196+(a-196)*depth],
        [edge-6,196+(b-196)*depth],[644,b]],'#1d3830',2,true,'#081918');
    }
    disc(edge-9,190,3.4,'#48685a');
    path([[edge,top],[edge,bottom]],'#7ab299',1);
    path([[637,284],[edge,bottom],[edge,284]],null,0,true,'#273b33');
    const light=gradient(c.createLinearGradient(0,284,0,408),'#caf2cdcc','#7eaf9888','#45705a21');
    path([[edge,284],[761,284],[853,408],[edge-171,408]],null,0,true,light);
    for (let i=-10;i<=10;i++) path([[699+i*35,284],[699+i*84,408]],'#04161165',1);
    for (const y of [290,300,315,340,379]) rect(0,y,960,1,'#08191366');
    glow(729,201,133,168,'#c6ffe254');
    glow(720,283,125,18,'#eaffc38a');
    rect(0,0,960,408,gradient(c.createLinearGradient(330,0,636,0),'#040f12','#040f12da','#040f1200'));
    // Chair and shadow separate in the light from the doorway.
    const float=10+18*ease(t/5)+4*sin(t*1.1);
    glow(716,313,61+float*.6,9+float*.12,'#071714d9');
    c.save(); c.translate(716,263-float); c.rotate(-.072+.10*sin(t*.66));
    const wood='#071516';
    path([[-23,-50],[-17,-50],[-15,-2],[-19,43],[-22,43],[-21,-2]],null,0,true,wood);
    path([[10,-54],[16,-54],[15,-4],[18,36],[15,36],[10,-4]],null,0,true,wood);
    for (let i=0;i<4;i++) path([[-12+i*6,-41],[-10+i*6,-1]],wood,1.6);
    path([[-22,-49],[13,-53],[13,-43],[-21,-39]],null,0,true,wood);
    path([[-21,-2],[15,-6],[28,2],[28,7],[-6,12],[-21,5]],null,0,true,wood);
    path([[-8,9],[-4,9],[-7,50],[-10,50]],null,0,true,wood);
    path([[23,5],[27,5],[30,44],[27,44]],null,0,true,wood);
    path([[-7,31],[27,26]],wood,2);
    path([[-7,31],[-20,25]],wood,2);
    c.restore();
    for (const [x,y,r,k] of stars.slice(0,130)) {
      const px=545+x*.37+7*sin(k*t), py=(y+390-t*(2+6*r))%371;
      disc(px,py,.22+.68*k,'#dcffda82');
    }
    logo(70,62,102,'#b3d2c1');
    type('INTERMISSION',71,151,'500 14px Mono','#abd5c5',5.5);
    title(name,69,218,42,429,'#e5f7ea');
    rect(71,282,344,1,'#487268');
    rect(71,282,344*(1-t/12),1,'#bfefcf');
    type('UP NEXT IN   00:'+n,71,327,'500 16px Mono','#baddcc',1.6);
  }

  function comicPrint() {
    const line='#102033', cream='#fff2cc', rand=makeRandom(61);
    rect(0,0,960,408,cream);
    rect(0,0,960,408,'#ffdc76');
    // Dots grow towards the edge of the printed panel.
    for (let j=0;j<71;j++) for (let i=0;i<94;i++)
      disc(6*i+3*(j%2),6*j,.25+1.55*(1-ease(i/67)),'#e9a845');
    path([[564,0],[960,0],[960,408],[469,408]],line,7,true,cream);
    path([[579,0],[960,0],[960,408],[484,408]],line,6,true,'#54bace');
    c.save();
    c.clip();
    for (let j=0;j<72;j++) for (let i=0;i<84;i++)
      disc(480+6*i+3*(j%2),6*j,1.3,'#238caa');
    for (let i=0;i<35;i++) {
      const a=i*tau/35;
      const ray=(r,u)=>[681+r*cos(u),162+r*sin(u)];
      path([ray(103+rand()*63,a),ray(480,a-.08),ray(480,a+.08)],null,0,true,
        i%3===0?'#fff3cd':'#abe1d9');
    }
    c.restore();
    for (let i=0;i<17000;i++) rect(rand()*960,rand()*408,1.5,1,'#512b1610');
  }

  function halftone(t,name,n) {
    scenery('comic',comicPrint);
    const line='#102033', cream='#fff3d3', teal='#196180', orange='#d73d27';
    function inked(d,color,width=4) {
      const shape=new Path2D(d);
      c.fillStyle=color; c.fill(shape);
      if (width) { c.strokeStyle=line; c.lineWidth=width; c.stroke(shape); }
    }
    // A helmeted courier in profile. Two folds of the scarf catch the breeze.
    c.save();
    c.translate(0,2*sin(t*.82));
    c.lineJoin='round';
    const wind=12*sin(t*1.36);
    inked('M730 267 Q824 '+(222+wind)+' 854 250 Q920 '+(277-wind)+' 981 189 L981 335 Q872 '+(379+wind)+' 748 302Z',orange,6);
    inked('M740 279 Q836 '+(248+wind)+' 875 278 Q924 '+(294-wind)+' 990 222 Q914 333 740 293Z','#842332',0);
    inked('M564 427 Q559 365 603 342 L671 305 L676 239 L765 210 L776 291 L889 345 Q923 365 944 427Z',teal,7);
    inked('M591 409 L617 362 L680 325 L648 379 L667 369 L656 414Z M714 409 L748 337 L802 312 L884 351 L825 340 L788 362 L825 354 L788 413Z',line,0);
    inked('M604 352 L679 312 L665 336 L600 370Z M834 338 L881 353 Q912 370 919 401 L883 367Z','#7acfd0',0);
    inked('M645 275 L666 242 L760 231 L802 259 L783 282 L810 300 L707 349 L645 321 L632 300Z',orange,6);
    inked('M644 299 L732 314 L784 283 L731 327Z M667 257 L757 241 L693 287Z',line,0);
    inked('M643 285 L708 302 L662 282 L746 300 L701 308Z','#ff9352',0);
    inked('M620 173 Q611 120 651 89 Q690 57 744 80 Q791 98 786 157 L771 227 L721 253 L687 291 L642 272 L638 240 L622 229 L628 206Z',teal,6);
    inked('M629 148 Q640 79 718 81 Q659 85 647 142Z M710 89 Q767 96 777 141 L758 119 L729 104Z','#93ddd5',0);
    inked('M682 83 L686 132 L705 155 L698 106 L713 121 L701 81Z M640 221 L681 209 L725 179 L701 240 L683 282 L656 268 L681 262 L684 238Z M724 227 L764 110 L778 137 L767 207Z',line,0);
    inked('M611 158 L749 124 L714 187 L644 221 L615 195Z','#ffb622',6);
    inked('M614 161 L729 134 L700 158 L626 186Z','#fff2a4',0);
    inked('M644 219 L710 184 L731 149 L671 193Z','#ec6424',0);
    c.save();
    c.clip(new Path2D('M614 161 L736 132 L710 184 L644 217 L617 195Z'));
    const shine=600+155*(.5-.5*cos(.69*t));
    path([[shine,137],[shine+14,137],[shine-21,225],[shine-35,225]],null,0,true,'#fffcea96');
    c.restore();
    inked('M716 191 L755 164 L751 211 L722 228Z',orange,5);
    path([[724,198],[746,182],[730,211]],null,0,true,'#ffdc76');
    for (let k=0;k<6;k++) path([[644+5*k,237-k],[646+5*k,250-k]],line,2);
    c.restore();
    // Speech balloon with a tail pointing into the panel.
    inked('M815 136 Q790 99 814 70 C836 42 910 38 925 84 Q941 140 864 148 L835 174 L842 146 Q825 145 815 136Z',cream,4);
    type(n,868,121,'700 57px Oswald',line,-1,'center');
    logo(67,57,117,line);
    c.save();
    c.translate(57,208); c.rotate(-.065); c.transform(1,0,-.18,1,0,0);
    c.lineJoin='round';
    type('INTERMISSION',0,0,'700 74px Oswald',line,-1);
    c.strokeStyle=line; c.lineWidth=6;
    c.strokeText('INTERMISSION',1,3);
    type('INTERMISSION',0,-2,'700 74px Oswald',cream,-1);
    type('INTERMISSION',0,-5,'700 74px Oswald',orange,-1);
    c.restore();
    rect(67,251,100,28,line);
    type('UP NEXT',78,271,'500 15px Mono',cream,2);
    title(name,66,326,32,391,line);
  }

  function rainCity() {
    const rand=makeRandom(1432);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,365),
      '#050d1b','#193049','#62819a','#9bbbbc'));
    glow(701,175,268,226,'#abc7cdce');
    for (let i=0;i<410;i++) {
      const x=320+rand()*782, y=145*rand()+36*cos(x*.02);
      glow(x,y,rand()*151,rand()*36,rand()<.6?'#101a2a32':'#a0c4d519');
    }
    // Dense, staggered windows fade into the low cloud over the city.
    for (let layer=0;layer<4;layer++) {
      const wall=['#53697d','#253e58','#12233a','#081221'][layer];
      for (let x=312;x<960;) {
        const w=12+(21+layer*15)*rand();
        const y=119+layer*52+rand()*115+55*cos((x-682)*.012);
        rect(x,y,w,408,wall);
        rect(x+4,y-8,w*.45,8,wall);
        rect(x+w*.74,y,w*.26,408,'#08122061');
        if (rand()<.58) {
          rect(x+w*.3,y-43,1,38,wall);
          disc(x+w*.3,y-43,1.15,'#ea6f4f');
        }
        for (let row=y+5;row<410;row+=6) {
          const on=rand()>.5;
          for (let col=x+2;col<x+w-3;col+=5) {
            if (on && rand()<.53) rect(col,row,3,2,rand()<.3?'#ffc497be':'#93d1deb0');
          }
        }
        x+=w+rand()*5;
      }
      if (layer<3) glow(706,248+layer*48,413,111,'#8cafbc88');
    }
    // Rain-slick parapet, a few broken lines of reflected light.
    path([[548,408],[638,328],[862,328],[960,399],[960,408]],null,0,true,'#060e1c');
    path([[612,351],[638,328],[862,328],[892,351]],null,0,true,'#233248');
    for (let j=0;j<180;j++) {
      const x=640+rand()*202, y=329+rand()*21;
      rect(x,y,rand()*23,.72,rand()<.7?'#94cacf4f':'#08101c89');
    }
    rect(0,0,646,408,gradient(c.createLinearGradient(305,0,646,0),
      '#040a14','#060d1ae9','#050d1caa','#07132255','#0b132100'));
    rect(0,340,960,68,gradient(c.createLinearGradient(0,340,0,408),'#070d1500','#040913ef'));
  }

  function nightwatch(t,name,n) {
    scenery('rainCity',rainCity);
    const shadow='#070e19', rim='#8fc9da';
    for (const direction of [-1,1]) {
      const x=720+direction*133, end=x+direction*72+68*sin(t*.39+direction);
      path([[x,301],[end-47,0],[end+47,0]],null,0,true,
        gradient(c.createLinearGradient(x,301,end,0),'#e6f7ff27','#dff3ff00'));
    }
    // The lookout's mantle is anchored at the shoulder. Folds travel away
    // from the clasp, with the largest displacement at the free edge.
    const drift=14*sin(t*1.26), ripple=9*cos(t*1.55);
    c.fillStyle='#111c30';
    c.fill(new Path2D(`M724 136 Q671 120 626 ${170+ripple}
      C587 ${212+ripple} 548 ${156+drift} 489 ${237+drift}
      Q521 ${210+drift} 551 ${225+ripple}
      Q594 ${249+ripple} 642 222 Q620 252 555 ${269+drift}
      Q665 ${280+ripple} 719 212Z`));
    c.fillStyle='#060e1bf7';
    c.fill(new Path2D(`M717 136 Q674 139 629 ${174+ripple}
      C576 ${215+ripple} 552 ${161+drift} 489 ${237+drift}
      Q535 ${181+drift} 575 ${216+ripple} Q647 250 684 173
      Q668 228 612 ${254+ripple} Q684 231 723 192Z`));
    c.fillStyle=shadow;
    c.fill(new Path2D(`M715 124 L712 106 Q713 87 728 87 Q743 86 746 100
      L746 108 L750 115 L746 117 L744 125 L735 125 L736 134
      L751 140 Q765 141 764 163 L770 186 L769 203 L775 227 L771 236
      L764 236 L760 215 L752 193 L749 174 L741 202 L746 221
      L757 245 L759 263 L768 294 L769 321 L786 329 L787 334 L754 334
      L751 309 L742 276 L737 268 L721 241 L715 272 L699 313 L697 327
      L707 333 L707 337 L676 337 L679 324 L685 283 L692 264 L695 226
      L700 202 L693 178 L685 199 L674 227 L669 235 L661 230 L665 216
      L673 191 L677 171 L684 145 L694 136 L710 133 Z`));
    path([[698,145],[712,125],[727,133],[747,130],[739,148],[735,177]],null,0,true,'#192940');
    path([[712,124],[730,139],[747,130],[742,140],[729,144]],null,0,true,'#476079');
    path([[721,95],[736,90],[744,101],[746,110],[738,100]],null,0,true,'#24374b');
    path([[738,110],[746,108],[743,111]],null,0,true,'#c5faff');
    path([[750,142],[759,145],[764,163],[758,150]],null,0,true,rim);
    path([[701,136],[685,148],[676,182],[688,152]],null,0,true,'#263855');
    path([[693,174],[686,200],[678,217],[693,188],[697,180]],null,0,true,'#1a2d43');
    path([[744,221],[758,245],[761,274],[754,250]],null,0,true,'#3e5870');
    path([[698,190],[707,200],[727,206],[704,207]],null,0,true,'#27364a');
    glow(724,335,79,6,'#030812ee');
    for (const [a,b,r,k] of stars.slice(0,535)) {
      const x=411+(a+1400-34*t*(1+k))%600, y=(b*1.2+t*(199+r*222))%432-21;
      path([[x,y],[x-2*k,y+12*k]],x<500?'#aec6d525':'#c9d9df56',.25+.58*r);
    }
    logo(66,60,102,'#d7e3ee');
    type('INTERMISSION',66,145,'500 14px Mono','#9bbed1',4.6);
    title(name,64,207,42,422,'#f1f5f5');
    rect(66,275,373,1,'#334555');
    rect(66,274,373*(1-t/12),2,'#d6976a');
    type('UP NEXT IN',66,329,'500 14px Mono','#a7c3d4',2);
    type('00:'+n,190,332,'500 23px Mono','#ffd4ad',1);
  }

  function mantle() {
    const rand=makeRandom(363);
    rect(0,0,960,408,'#080f1a');
    glow(480,0,532,368,'#254362');
    glow(480,0,273,186,'#6c7978a3');
    // The edge of each cape folds back on itself. Darken the inner hem and
    // pick out the raised fabric with a narrow strip of light.
    for (const side of [-1,1]) {
      c.save();
      c.translate(480,0); c.scale(side,1);
      const cloth = new Path2D('M212 0 C380 92 311 247 391 411 H490 V0Z');
      c.fillStyle='#4d0e1d'; c.fill(cloth);
      c.save();
      c.clip(cloth);
      for (let i=0;i<6;i++) {
        const x=238+i*33;
        const curve = new Path2D(`M${x} -29 C${x+160} 91 ${x+43} 230 ${x+181} 485`);
        for (const [thick,color] of [[82,'#230912'],[53,'#510e20'],[27,'#851b2c'],[7,'#ae3236']]) {
          c.lineWidth=thick;
          c.strokeStyle=color;
          c.stroke(curve);
        }
      }
      rect(200,0,300,408,gradient(c.createLinearGradient(246,0,446,395),
        '#51111c38','#1a04125a','#030915db'));
      for (let i=0;i<19400;i++) rect(220+rand()*260,rand()*408,1,.7,'#ffb0921c');
      c.restore();
      c.lineWidth=1.4;
      c.strokeStyle=gradient(c.createLinearGradient(210,0,391,408),'#e48550','#881c30','#0d0b13');
      c.stroke(cloth);
      c.restore();
    }
    for (let i=0;i<80;i++) {
      const x=rand()*960;
      path([[480+(x-480)*.26,-6],[x-35,365],[x+25,365]],null,0,true,
        gradient(c.createLinearGradient(0,0,0,348),'#ffe3ab07','#ffda9500'));
    }
    rect(0,0,960,408,gradient(c.createRadialGradient(480,158,178,480,158,524),
      '#03071100','#020308bc'));
  }

  function ascendant(t,name,n) {
    scenery('mantle',mantle);
    const ivory='#fff3d8', gold='#e9c28a';
    for (const [a,b,r,k] of stars.slice(0,175)) {
      const x=a+9*sin(t*r+k*15), y=(b*1.29+462-t*(4+k*10))%462-18;
      const visibility=max(ease((Math.abs(x-480)-262)/46),ease((170-y)/42));
      if (!visibility) continue;
      const shine=.4+.34*sin(6*a+t*1.5);
      c.globalAlpha=shine*visibility;
      glow(x,y,r*6,r*6,'#ffad4777');
      disc(x,y,r*1.25,'#ffdf9e');
    }
    c.globalAlpha=1;
    c.save();
    c.translate(480,99);
    const scale=.95+.065*ease(t/12);
    c.scale(scale,scale);
    const sweep=310*sin((t-2.5)*.46);
    const alloy = gradient(c.createLinearGradient(-307+sweep,-194,307+sweep,194),
      '#ac733e','#f4db9b','#af7234','#ffeca8','#fffbe3','#c48844','#ffe7a9','#bc8244','#fff3c2');
    const bevel=gradient(c.createLinearGradient(0,-50,0,54),
      '#ffedbd','#96632a','#ffe69c','#78401a','#edbc64');
    // A pair of stepped wings flanks the two original contours of the FansCut icon.
    for (const side of [-1,1]) {
      c.save(); c.scale(side,1);
      for (let i=0;i<3;i++) {
        const x=69-i*5, y=-31+i*22, edge=224-i*38;
        const plate=[[x,y],[edge,y-20],[edge-27,y+2],[x-4,y+17]];
        path(plate.map(([a,b])=>[a,b+5]),'#281b14',1,true,'#4a2b1d');
        path(plate,bevel,1.5,true,alloy);
        path([[x-3,y+16],[x+6,y+8],[edge-27,y+1]],null,0,true,'#7648198a');
        path([[x+1,y+1],[edge-3,y-19]],'#fff3c9',1.2);
      }
      c.restore();
    }
    for (let y=5;y>=0;y--) {
      c.save();
      c.translate(-53,-43+y); c.scale(.194,.194);
      c.fillStyle=y===0?alloy:bevel;
      c.fill(frame); c.fill(tile);
      c.strokeStyle=y===0?'#ffedbd':'#68401d';
      c.lineWidth=4; c.stroke(frame); c.stroke(tile);
      c.restore();
    }
    const x=192*sin((t-2.5)*.46);
    const y=-32-Math.abs(x)*.075;
    glow(x,y,73,2,'#ffde91b3');
    glow(x,y,19,15,'#fff3cb9d');
    c.restore();
    type('INTERMISSION',483,179,'500 14px Mono',gold,5.5,'center');
    const light=gradient(c.createLinearGradient(0,207,0,271),white,ivory,'#dfb87c');
    title(name,480,233,46,607,light,'center');
    for (const side of [-1,1]) {
      const x=480+side*108;
      rect(x,302,side*91,1,gradient(c.createLinearGradient(x,0,x+side*91,0),gold,'#dca96500'));
    }
    type('UP NEXT IN   00:'+n,481,308,'500 15px Mono',ivory,1.5,'center');
    logo(436,350,88,gold);
  }

  function secondwind(t,name,n) {
    const midnight='#0b1326', amber='#ffb946', paper='#fff6df';
    const cel = (shape,fill) => { c.fillStyle=fill; c.fill(new Path2D(shape)); };
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,535,388),midnight,'#15294b','#174d63'));
    // One continuous close-up inside a diagonal manga panel.
    c.save();
    path([[597,0],[960,0],[960,408],[453,408]],null,0,true);
    c.clip();
    const zoom=1+.045*ease(t/12);
    c.translate(719,204); c.scale(zoom,zoom); c.translate(-719,-204);
    rect(410,-8,580,435,gradient(c.createLinearGradient(570,280,920,82),
      '#ffdf9b','#f2a069','#cf604b','#632739'));
    cel('M492 300 Q611 234 700 255 L864 214 L973 408 L629 433 L601 354 L643 307 L534 364Z','#ffbf7f');
    cel('M598 244 L661 303 L833 251 L785 320 L879 277 L999 396 L995 163 L627 96Z','#bb5043');
    cel('M568 189 L629 182 L671 249 L619 227 L568 293 L589 235Z','#8c3641');
    cel('M557 266 L603 221 L540 347 L520 336Z',paper);
    cel('M582 112 Q647 161 662 192 Q752 91 917 80 L784 88 L943 3 L607 -8Z','#69273c');
    // Thick ink above the eye and a clipped, faceted amber iris.
    const lid = new Path2D('M623 224 Q742 137 885 134 Q836 226 757 250 Q707 263 650 248Z');
    c.save(); c.clip(lid);
    rect(594,128,300,145,'#fff5dd');
    cel('M603 247 L672 183 Q761 129 891 117 L873 150 Q744 166 625 243Z','#a48b97');
    const x=716+4*ease((t-3)/.6), y=201;
    disc(x,y,60,gradient(c.createLinearGradient(0,146,0,254),
      '#1e1529','#772038','#f05a16','#ffb824','#ffe680'),midnight,7);
    for (let i=0;i<51;i++) {
      const a=i*tau/51, r=36+13*noise[i];
      path([[x+r*cos(a),y+r*sin(a)],[x+53*cos(a),y+53*sin(a)]],'#ffeb897b',1.8);
    }
    disc(x,y-2,30,midnight);
    disc(x+28,y-15,10,'#fffcef');
    disc(x+42,y-4,4,paper);
    disc(x-22,y+30,5,'#ffeb8b');
    glow(x-29,y+20,79,3,'#fff29cce');
    c.restore();
    cel('M617 228 Q740 122 903 124 L886 136 Q751 144 617 228Z',midnight);
    cel('M648 247 Q723 267 790 236 Q733 272 648 247Z M653 265 L731 271 L694 272Z',midnight);
    cel('M593 133 L637 182 Q786 52 915 47 Q806 61 638 208Z',midnight);
    cel('M573 152 L611 196 L601 192Z M742 287 L797 261 L781 276Z M816 283 L882 227 L864 256Z','#80353e');
    for (let i=0;i<5;i++) path([[635+i*7,276],[623+i*7,296-i]],'#b04c40',1.7);
    // Locks pivot very slightly around the hairline.
    c.save(); c.translate(790,0); c.rotate(.017*sin(1.84*t)); c.translate(-790,0);
    cel('M475 -12 H994 V447 L921 354 L914 395 L847 251 L909 308 L899 162 L820 275 L859 137 L766 218 Q868 85 832 48 L691 150 L750 62 Q662 142 579 153 L637 74 L550 148 L476 171Z',midnight);
    cel('M524 12 L717 -5 L620 111 L692 35 L663 89 L799 -5 L744 93 L836 14 L861 61 L886 -4 L947 -3 L866 158 L898 56 L855 114 L870 28 L856 56 L842 19 L724 121 L772 39 L646 121 L701 48 L610 132 L661 49 L516 157Z','#1c4861');
    cel('M641 55 L708 8 L658 31 L684 6 L730 0Z M799 46 L843 1 L855 13 L842 10Z M888 126 L923 31 L929 65Z','#53a3ad');
    cel('M977 91 L911 296 L928 248 L943 339 L969 376Z','#25526a');
    cel('M781 206 Q843 132 846 66 L838 139Z M879 166 L831 259 L897 182Z','#ffab56');
    c.restore();
    cel('M460 344 L599 383 L817 366 L709 411 L396 464Z','#9d2935');
    cel('M453 334 L601 375 L751 373 L598 392Z','#ff6442');
    c.restore();
    path([[597,0],[453,408]],amber,4);
    for (const [a,b,r,k] of stars.slice(0,140)) {
      const u=((a+t*(95+113*r))%1210)-135, v=b*1.48-33-u*.08;
      if (v>68 && v<350) continue;
      path([[u,v],[u+106*k,v-8*k]],r>.62?'#ffe2848a':'#9edffc53',.5+k);
    }
    logo(62,65,109,paper);
    c.save(); c.translate(54,196); c.transform(1,-.049,-.18,1,0,0);
    type('INTERMISSION',-2,4,'700 69px Oswald','#e14b32',-.6);
    type('INTERMISSION',0,0,'700 69px Oswald',paper,-.6);
    c.restore();
    path([[57,215],[455,195],[62,221]],null,0,true,amber);
    type('UP NEXT IN   00:'+n,62,270,'500 15px Mono',amber,1.8);
    title(name,61,322,32,374,paper);
  }

  function sumiHills() {
    const rand=makeRandom(931);
    const parchment='#eee7d4';
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,180,408),
      '#d5cfbd',parchment,'#f4efde','#ccc6b4'));
    disc(707,180,132,gradient(c.createLinearGradient(0,48,0,312),'#ac2921','#ce4734','#dc714c'));
    for (let i=0;i<45;i++) {
      const y=102+rand()*159;
      glow(500+rand()*419,y,58+rand()*135,rand()*5,parchment+'60');
    }
    for (let j=0;j<4;j++) {
      const ridge=[], color=['#a39e90','#86867a','#62675f','#444945'][j];
      for (let x=345;x<=960;x++) {
        const y=163+58*j-79*field(x/129,31+j*7)-35*field(x/47,41+4*j)
          -12*field(x/15,17+14*j)+rand()*5+99*cos((x-689)/167);
        ridge.push([x,y]);
      }
      path([...ridge,[960,408],[345,408]],null,0,true,color);
      for (const [x,y] of ridge) {
        if (rand()<.17) path([[x,y],[x-11-rand()*16,y+rand()*55]],'#302b292a',rand()*3);
      }
      rect(345,146+j*56,615,262-j*56,gradient(c.createLinearGradient(0,146+j*56,0,272+j*48),
        parchment+'00',parchment+'bb',parchment));
    }
    rect(0,0,575,408,gradient(c.createLinearGradient(348,0,575,0),parchment,parchment+'00'));
    // The edge of the foreground is broken up like a dry brush.
    const ground=x=>343+.00072*(x-743)**2+4*sin(x*.045)+rand()*6;
    for (let x=406;x<960;x++) {
      const y=ground(x);
      rect(x,y,1.4,84,'#202727');
      if (rand()<.72) path([[x,y+7],[x-18*rand(),y-rand()*28],[x+3,y+4]],null,0,true,'#252928');
      if (rand()<.35) rect(x,y+rand()*42,rand()*7,rand()*2,'#f2e8cf5b');
    }
    for (let i=0;i<32000;i++) {
      rect(rand()*960,rand()*408,rand()*2,.8+rand()*.7,rand()<.5?'#4f41251a':'#fff4d227');
    }
  }

  function ronin(t,name,n) {
    scenery('sumi',sumiHills);
    const soot='#161e20', red='#a02c24', cloth='#394040';
    const brush=(shape,color=soot)=>{c.fillStyle=color; c.fill(new Path2D(shape));};
    const wind=8*sin(1.37*t);
    // Hat, layered haori, pleated trousers and sandals.
    brush(`M696 145 L726 137 L737 152 Q759 155 767 178 L780 215
      Q797 ${242+wind} 841 ${249+wind} Q817 268 758 263 L735 241 L710 242
      L658 267 L646 257 L657 218 L668 180 Q669 161 696 145Z`);
    brush('M705 232 L662 287 L646 318 L683 327 L700 324 L724 296 L719 326 L766 336 L798 318 L746 225Z');
    brush('M669 308 L686 312 L671 342 L649 348 L632 346 L633 341 L655 334Z M735 319 L755 319 L759 345 L730 350 L720 345 L739 337Z');
    brush('M676 218 L694 167 L684 231 L667 251Z M710 237 L666 309 L690 260Z M737 237 L752 280 L751 264 L782 315 L756 300 L765 321 L728 262 L728 305 L720 249Z M738 166 L752 203 L792 251 L754 238Z',cloth);
    brush('M683 115 L729 107 L725 150 L711 161 L691 150 L690 142 L684 140Z');
    brush('M686 124 L704 124 L693 137 L692 146 L684 139 L680 138Z','#aa8870');
    brush('M645 140 L708 90 L772 119 Q725 136 645 140Z');
    brush('M653 135 L708 93 L760 117 L711 110 L672 129 L702 109Z','#424847');
    for (let i=0;i<22;i++) {
      const x=650+i*5.3;
      path([[707,94],[x,134-(x-650)*.135]],'#ece2c841',.85);
    }
    brush('M641 139 Q708 132 777 117 Q730 136 641 141Z');
    // Scabbard stays at the belt. Only the knotted scarf catches the wind.
    brush('M680 226 Q810 244 893 217 L894 223 Q825 249 685 235Z');
    path([[685,228],[774,235],[816,233]],'#ab8f68',1.6);
    path([[681,230],[623,218]],soot,8);
    path([[682,216],[676,242]],soot,5);
    for (let i=0;i<9;i++) path([[626+i*5,216+i],[628+i*5,222+i]],'#b99a71',1.4);
    brush('M689 148 L717 157 L735 142 L745 152 L714 171 L687 156Z',red);
    brush(`M724 151 Q772 ${139+wind} 806 ${158-wind}
      Q851 ${176-wind} 892 ${134+wind} Q851 ${189-wind} 806 ${170-wind}
      Q772 ${150+wind} 729 160Z`,red);
    brush(`M732 155 Q795 ${169+wind} 815 ${189+wind} L797 ${184+wind}Z`,'#752721');
    for (const [a,b,r,k] of stars.slice(0,29)) {
      const x=458+(a+t*(28+26*k))%533, y=(b+t*(9+17*r)+9*sin(t+a))%428;
      c.save();
      c.translate(x,y); c.rotate(a+t*1.7);
      c.scale(.23+r*.59,.22+Math.abs(sin(b+t))*.48);
      brush('M-8 0 Q-2 -8 10 -1 Q2 7 -8 0Z',k>.25?'#ac3228':'#7e5742');
      c.restore();
    }
    logo(195,63,110,soot);
    type('Intermission',250,180,'63px Georgia, serif',soot,-1,'center');
    path([[87,213],[315,208],[416,211],[231,216]],null,0,true,red);
    type('UP NEXT IN   00:'+n,250,267,'500 15px Mono',red,1.7,'center');
    title(name,250,313,32,388,soot,'center');
  }

  function twilight() {
    const rand=makeRandom(771);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,265),
      '#111e51','#263e84','#5c67ac','#bc83bb','#ffaaa1','#ffdeab'));
    glow(731,248,271,168,'#ff986765');
    for (const [x,y,r] of stars.slice(0,840)) disc(x,y,r*.95,'#fff5ee90');
    // Sunlit cumulus banks, built up in three passes from the same silhouette.
    function clouds(x,y,size) {
      const tufts=[];
      for(let j=0;j<95;j++) {
        const a=rand()*2-1;
        const h=(1-a*a)*(.35+.58*rand());
        tufts.push([x+a*size*1.25,y-h*size*.67,(.07+.23*rand())*size*(1-.65*Math.abs(a))]);
      }
      for(const [offset,top,base] of [[0,'#ffdfbc','#ffb3ac'],[.036,'#ffadad','#b17bbb'],
        [.12,'#b788c5','#7463a7']]) {
        const fill=gradient(c.createLinearGradient(0,y-size,0,y),top,base);
        for (const [u,v,r] of tufts) disc(u-offset*size*.28,v+offset*size,r,fill);
      }
    }
    for (const p of [[-6,236,185],[155,227,88],[959,219,177],[799,215,71],
      [691,237,49],[312,231,46]]) clouds(...p);
    for(let i=0;i<155;i++) {
      const x=rand()*960,y=153+rand()*105;
      glow(x,y,rand()*122,rand()*4,'#ffceba5a');
    }
    for (let layer=0;layer<4;layer++) {
      const points=[];
      for (let x=0;x<=960;x+=2) {
        const h=237+layer*19 - 43*field(x/129,layer*12)
          - 15*field(x/41,layer*13) - 4*rand() + 29*cos((x-584)/181);
        points.push([x,h]);
      }
      path([...points,[960,343],[0,343]],null,0,true,
        ['#8c72a3','#605b8b','#444673','#222e57'][layer]);
    }
    glow(720,254,165,61,'#ffb392ed');
    glow(717,253,69,14,'#fff2bdae');
    for (let i=0;i<1100;i++) {
      const x=rand()*960,y=261+rand()*48;
      if (y<285+19*cos(x*.017) || rand()<.25) continue;
      rect(x,y,1.8,1.2,rand()<.7?'#ffbc92':'#9dd6fc');
    }
    rect(0,304,960,104,gradient(c.createLinearGradient(0,304,0,408),
      '#ec9a9c','#60598a','#28366b','#19294d'));
    glow(710,318,115,106,'#ff9c7690');
    for (let i=0;i<900;i++) {
      const x=rand()*960,y=304+104*rand();
      rect(x,y,rand()*28,.4+rand()*.8,rand()<.5?'#ffeed140':'#0e175049');
    }
    // Bridge and the viaduct's reflection.
    const steel='#152040';
    rect(0,291,960,8,steel);
    rect(0,290,960,1,'#ffcb93');
    for(let x=0;x<980;x+=139) {
      path([[x-28,297],[x+28,297],[x+8,308],[x+6,330],[x-6,330],[x-8,308]],null,0,true,steel);
      rect(x-5,330,10,66,'#15204485');
    }
    glow(480,127,346,158,'#17255981');
  }

  function skyrail(t,name,n) {
    scenery('twilight',twilight);
    for (const [x,y,r] of stars.slice(0,64)) {
      if (y<116 && Math.abs(x-480)>92)
        spark(x,y,r*(2.7+1.8*cos(t+x)),'#fff4da');
    }
    // The train moves at a constant speed. Window reflections track each carriage.
    const front=305+t*56;
    for (let i=0;i<7;i++) {
      const x=front-115*(i+1);
      c.save(); c.translate(x,265);
      c.fillStyle='#192245';
      c.fill(new Path2D(i===0?'M0 25 V3 L3 0 H104 L112 10 V25 Z':'M0 25 V3 L3 0 H109 L113 3 V25 Z'));
      rect(2,2,103,2,'#827599');
      rect(0,19,111,2,'#cd6460');
      rect(38,-2,36,3,'#182343');
      for (let j=0;j<10;j++) {
        const u=5+j*10;
        rect(u,7,7,8,(i+j)%5?'#ffdc9e':'#ed9975');
        if ((i+j)%3===0) rect(u+2,11,3,4,'#875675');
        const height=62+13*sin(x*.04+j);
        rect(u,height,6,.9,'#ffca9099');
        rect(u+2,height+5,4,.7,'#ffdfae72');
      }
      glow(53,11,66,14,'#ffc87851');
      if (i===0) {
        rect(108,13,4,3,'#fffedd');
        glow(113,15,35,6,'#ffdd90');
      }
      c.restore();
    }
    for (let x=-10;x<980;x+=169) {
      rect(x,233,3,61,'#171e39');
      rect(x-6,239,25,2,'#171e39');
      c.beginPath(); c.moveTo(x,240); c.quadraticCurveTo(x+85,250,x+169,240);
      c.strokeStyle='#161e399e'; c.lineWidth=.85; c.stroke();
    }
    for(let i=0;i<50;i++) {
      const x=701+41*sin(i*11.3)+6*sin(t*1.61+i);
      rect(x,310+i*1.65,10+11*noise[i],.85,'#ffe4ad8a');
    }
    logo(429,36,102,'#fff8e9');
    c.save();
    c.shadowColor='#15285eb0'; c.shadowBlur=11;
    type('INTERMISSION',482,99,'500 13px Mono','#ffdfcb',4.7,'center');
    title(name,480,148,45,612,'#fff8f1','center');
    c.restore();
    rect(0,336,960,72,gradient(c.createLinearGradient(0,336,0,408),'#0d164100','#101938df'));
    type('UP NEXT IN   00:'+n,481,373,'500 15px Mono','#fff0d6',1.7,'center');
  }

  function frontierPrint() {
    const rand=makeRandom(720), sepia='#40251c', paper='#f2d6a3';
    rect(0,0,960,408,gradient(c.createRadialGradient(465,193,110,465,193,633),
      '#ffe8b6',paper,'#cc9961'));
    c.save();
    c.strokeStyle=sepia; c.lineWidth=1.5; c.strokeRect(18,18,924,372);
    c.lineWidth=.7; c.strokeRect(23,23,914,362);
    for (const x of [23,937]) for (const y of [23,385]) {
      disc(x,y,7,sepia); disc(x,y,3,paper);
    }
    disc(705,204,167,null,sepia,2);
    disc(705,204,161,gradient(c.createLinearGradient(0,52,0,308),
      '#277a7c','#8cb59c','#f5d997'),sepia,4);
    c.clip();
    disc(699,198,106,'#ffe49e');
    for (let i=0;i<45;i++) {
      const x=521+rand()*373,y=81+rand()*167;
      path([[x,y],[x+rand()*103,y+2],[x-21,y+3]],null,0,true,'#fff0bc8a');
    }
    path([[529,205],[579,210],[597,232],[666,245],[752,241],[785,210],
      [797,185],[801,163],[823,162],[832,199],[844,205],[854,180],[890,181],
      [890,389],[523,389]],null,0,true,'#ce6c3e');
    path([[527,222],[580,241],[605,243],[639,262],[697,277],[772,254],
      [831,246],[890,221],[890,360],[529,360]],null,0,true,'#9b462b');
    for (let i=0;i<70;i++) rect(523+rand()*350,259+rand()*48,rand()*77,1,'#ffd7816b');
    path([[537,291],[645,313],[704,318],[809,302],[888,276],[888,384],[540,384]],null,0,true,sepia);
    for (let x=550;x<856;x++) {
      const y=313-.0013*(x-698)**2;
      path([[x,y+9],[x-rand()*6,y-rand()*9],[x+2,y+8]],null,0,true,sepia);
    }
    c.restore();
    // Letterpress rules and two small five-point stars.
    for (const y of [109,216]) {
      rect(73,y,400,2,sepia); rect(73,y+5,400,.8,sepia);
    }
    for (const x of [150,396]) {
      const points=Array.from({length:10},(_,i)=>{
        const r=i%2 ? 5 : 12, a=i*PI/5-PI/2;
        return [x+cos(a)*r,74+sin(a)*r];
      });
      path(points,null,0,true,'#a54023');
    }
    logo(212,60,121,sepia);
    c.save();
    c.translate(273,191); c.scale(.7,1);
    type('INTERMISSION',2,3,'bold 71px Georgia, serif','#bd7643',.2,'center');
    type('INTERMISSION',0,0,'bold 71px Georgia, serif',sepia,.2,'center');
    c.restore();
    for (let i=0;i<45500;i++) {
      rect(rand()*960,rand()*408,rand()*2,.5+rand(),rand()<.5?'#58230d20':'#fff1c526');
    }
  }

  function saddle(t,name,n) {
    scenery('frontier',frontierPrint);
    const brown='#351f19', hide='#6a3822', rust='#a23a20';
    const draw=(d,color=brown)=>{c.fillStyle=color; c.fill(new Path2D(d));};
    const swing=9*sin(t*1.32)+3*sin(t*2.19);
    // Tail, far legs and withers of a resting horse.
    draw(`M763 197 Q798 189 798 227 Q798 259 ${814+swing} 275
      Q${786+swing} 267 786 242 Q${787+swing} 269 ${805+swing} 291
      Q775 273 778 220Z`);
    draw('M658 219 L671 231 L665 264 L657 289 L650 309 L652 316 L637 316 L642 308 L651 274 L651 245Z M737 222 L759 235 L744 269 L753 284 L753 310 L738 313 L744 305 L744 286 L729 268Z',hide);
    draw('M635 157 Q653 145 676 180 Q691 199 730 193 Q784 182 785 216 Q784 234 771 246 L783 271 L780 281 L786 299 L785 310 L770 310 L777 301 L770 276 L744 238 Q716 254 685 247 L678 266 L682 301 L679 309 L677 318 L660 318 L669 307 L671 275 L667 258 Q642 245 645 215 L646 186 L626 199 L608 221 L597 218 L595 210 L613 178 L614 164 L612 147 L624 160 L628 143Z');
    draw('M627 161 Q653 150 676 187 L664 182 L672 196 L648 174 L632 170Z M655 211 Q651 240 676 242 L666 231Z M737 200 Q767 189 779 209 Q768 201 753 218Z',hide);
    disc(619,179,1.7,'#ffe6ab');
    path([[600,204],[614,210],[630,174],[618,167]],'#deac65',1.6);
    c.beginPath(); c.moveTo(612,210); c.quadraticCurveTo(642,235,676,176);
    c.strokeStyle=brown; c.lineWidth=1.9; c.stroke();
    draw('M684 193 L736 194 L730 217 L682 214Z',rust);
    path([[685,208],[725,211],[731,196]],'#ebb966',2);
    // Rider, hat, boot and coiled lariat.
    draw('M694 114 L718 111 L715 128 L726 137 L720 177 L729 193 L720 203 L697 212 L701 238 L681 240 L681 236 L689 230 L681 204 L693 194 L696 175 L696 152 L683 173 L667 178 L662 172 L679 162 L687 138 L699 129Z');
    draw('M680 113 Q688 111 692 107 L695 93 Q700 88 705 92 L717 90 L721 104 L735 102 Q734 110 715 113 L694 118 Q684 118 680 113Z');
    draw('M696 115 L709 114 L701 126 L696 124 L692 123Z',hide);
    draw('M693 136 L699 155 L693 167 L687 162Z M715 134 L725 138 L717 169 L708 164Z',hide);
    draw('M695 193 L717 196 L693 207 L699 228 L690 228 L683 204Z',hide);
    draw(`M694 128 L716 125 Q738 ${124+swing} 752 ${134+swing} Q733 ${130+swing} 719 132 L703 145Z`,rust);
    for (let i=0;i<3;i++) disc(726,206,9+i*2,null,'#d49e55',1);
    for (let i=0;i<3;i++) {
      const x=598+4.8*t+15*i,y=105-i*5+3*sin(t+i),flap=2*sin(3*t+i);
      path([[x-6,y-flap],[x,y+2],[x+6,y-flap]],brown,1.3);
    }
    type('UP NEXT IN   00:'+n,273,267,'500 16px Mono',rust,1.8,'center');
    title(name,273,315,31,393,brown,'center');
  }

  function lastLight() {
    const rand=makeRandom(917);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,40,0,394),
      '#160f16','#611e20','#cd4c29','#46141d'));
    glow(674,227,311,233,'#f570348a');
    for (let i=0;i<220;i++) {
      const x=rand()*960,y=rand()*300;
      glow(x,y,45+rand()*130,1+rand()*6,'#1d0a152b');
    }
    // A row of false-front storefronts fades into dust.
    for (let x=352;x<960;x+=73) {
      const y=237+rand()*48;
      rect(x,y,69,178,'#501921');
      rect(x-2,y,73,4,'#38111a');
      rect(x+9,y-11,51,12,'#491821');
      for (let i=0;i<3;i++) rect(x+7+i*21,y+17,12,21,'#29111b');
      rect(x-3,y+48,79,7,'#270e14');
      rect(x,y+55,73,78,'#341018');
      for (let i=0;i<3;i++) rect(x+3+i*30,y+53,4,73,'#180e14');
    }
    glow(652,328,450,74,'#d2523182');
    rect(0,0,637,408,gradient(c.createLinearGradient(175,0,637,0),
      '#090a10','#0d0b11fc','#100a11c1','#160d1100'));
    rect(0,300,960,108,gradient(c.createLinearGradient(0,300,0,408),'#0e0c1100','#0e0b12'));
    for (let i=0;i<23700;i++) rect(rand()*960,rand()*408,rand()*2,1,'#ffb08710');
  }

  function outlaw(t,name,n) {
    scenery('lastLight',lastLight);
    const night='#0d0c12', copper='#b64228', rim='#ffb05d';
    const brush=(shape,color=night)=>{c.fillStyle=color; c.fill(new Path2D(shape));};
    c.save();
    c.translate(735,192);
    const scale=1+.042*ease(t/12);
    c.scale(scale,scale); c.translate(-735,-192);
    // A narrow wedge of firelight catches the cheek beneath the brim.
    brush('M668 132 L678 172 L658 209 L677 215 L681 242 L704 270 L706 294 L803 278 L788 229 Q827 214 818 148Z');
    brush('M677 172 L658 209 L680 213 L674 205 L698 187 L706 206 L725 175Z','#682327');
    brush('M680 172 L658 209 L671 211 L667 207 L684 184Z',rim);
    brush('M704 184 L749 173 L711 199 L693 204Z','#8d3024');
    brush('M697 180 L726 174 L716 181Z','#ee8637');
    brush('M797 156 L839 231 L813 212 L826 241 L779 224Z');
    // Weathered felt hat, pinched crown and a stitched leather band.
    brush('M618 144 L636 104 L648 40 Q651 25 676 29 L731 39 Q775 9 796 27 L822 114Z');
    brush('M636 116 L651 44 Q654 30 671 33 L741 52 L683 49 L654 68Z','#632125');
    brush('M623 130 L638 99 Q738 117 815 75 L824 115 L657 162Z','#452024');
    path([[636,105],[689,108],[749,100],[809,83]],'#a0492b',1.5);
    for (let x=756;x<=811;x+=13) disc(x,104-(x-756)*.29,2.8,'#d07b40');
    brush('M505 128 Q609 160 725 124 Q853 79 928 90 Q948 94 917 113 Q823 167 689 170 Q543 178 505 128Z');
    brush('M506 128 Q614 155 725 123 Q843 82 930 90 Q841 87 730 128 Q576 167 506 128Z',rim);
    brush('M519 141 Q562 166 689 163 Q582 181 519 141Z','#642222');
    // The scarf edge stirs while the figure holds still.
    const wind=7*sin(t*1.53);
    brush(`M679 226 L791 196 L815 209 Q870 ${203+wind} 895 ${228+wind}
      Q928 255 978 ${226-wind} Q926 ${287+wind} 879 251 Q834 226 791 247
      L720 299 L671 242Z`,'#83211e');
    brush('M675 228 L754 211 L707 234 L775 222 L693 253 L681 240 L723 230Z',copper);
    brush('M675 236 L736 276 L803 224 Q921 268 992 352 L993 442 L490 442 Q516 337 580 310Z');
    brush('M531 372 L579 309 L676 239 L642 281 L581 319Z',copper);
    brush('M560 382 L659 274 L737 318 L816 259 L942 325 L816 274 L738 336 L657 286Z','#4b2021');
    brush('M572 399 L657 311 L739 361 L821 295 L968 370 L820 316 L739 381 L655 328Z','#773023');
    for(let i=0;i<8;i++) {
      const x=671+18*i, y=347+min(i,7-i)*12;
      path([[x-5,y],[x,y-6],[x+5,y],[x,y+6]],null,0,true,'#aa6540');
    }
    c.restore();
    for (const [x,y,r,k] of stars.slice(0,130)) {
      const px=457+(x+t*(7+19*k))%524, py=(y+461-t*7*r)%426;
      glow(px,py,4*k,4*k,'#ff922e50');
      rect(px,py,2*r,k,'#ffae68a6');
    }
    logo(62,60,108,'#eac9a0');
    type('INTERMISSION',60,185,'700 64px Oswald','#eed6b6',.55);
    rect(63,214,387,1,'#5f3835');
    rect(63,213,387*(1-t/12),2,'#cd5737');
    type('UP NEXT IN   00:'+n,63,268,'500 15px Mono','#eb9464',2);
    title(name,62,318,31,402,'#f5e5ce');
  }

  function desertSky() {
    const rand=makeRandom(339);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,293),
      '#202040','#4b345b','#97516a','#dc6152','#ff9149','#ffce6d'));
    glow(489,264,358,155,'#ffb1399c');
    for (let j=0;j<160;j++) {
      const x=960*rand(),y=rand()*199;
      disc(x,y,rand()*.85,'#ffdfc985');
    }
    for (let i=0;i<450;i++) {
      const x=rand()*1210-120;
      const y=90+rand()*146+cos(.013*x)*18;
      glow(x,y,24+rand()*154,1+rand()*4,rand()<.5?'#ffb26f2b':'#57264524');
    }
    glow(480,113,370,151,'#26173968');
  }

  function desertValley() {
    const rand=makeRandom(936);
    // Distant ridges, each softened by a little more atmospheric haze.
    for (let j=0;j<4;j++) {
      const edge=[];
      for (let x=0;x<=960;x++) {
        const h=264+18*j - 23*field(x/54,j*8) - 9*field(x/15,j*11)
          - rand()*3 + 21*cos((x-476)/133);
        edge.push([x,h]);
      }
      path([...edge,[960,408],[0,408]],null,0,true,
        ['#ca5d45','#a94641','#813643','#51223b'][j]);
    }
    function mesa(x,y,w,h,face,lit,side) {
      c.save();
      c.translate(x,y); c.scale(side,1);
      const outline=[
        [-1.34,1],[-.66,.7],[-.53,.58],[-.51,.28],[-.46,.26],[-.44,.08],
        [-.37,.08],[-.35,0],[.18,.005],[.21,.05],[.39,.05],[.41,.22],
        [.46,.28],[.48,.48],[.56,.53],[.62,.68],[1.54,1],[1.72,1.4],[-1.6,1.4]
      ].map(([u,v])=>[u*w,v*h]);
      path(outline,null,0,true,face);
      c.clip();
      path([[w*.15,0],[w*.28,h*.4],[w*.18,h*.48],[w*.38,h*.73],
        [w*.05,h*.98],[w*.27,h*1.4],[w*1.8,h*1.4],[w*1.8,0]],null,0,true,lit);
      for(let i=0;i<120;i++) {
        const u=(rand()-.5)*w*1.4, v=rand()*h;
        path([[u,v],[u+rand()*3,v],[u+rand()*6,v+rand()*h*.4]],null,0,true,
          rand()<.45?'#ff9a4c21':'#2f132a44');
      }
      for (let i=0;i<68;i++) {
        const v=rand()*h;
        rect(-w,v,2*w,rand()*2.4,rand()<.35?'#24091a29':'#f9975314');
      }
      c.restore();
    }
    mesa(633,214,39,86,'#a13c37','#ed7741',-1);
    mesa(299,207,49,82,'#8a3436','#dc5938',1);
    mesa(210,165,94,143,'#66243a','#b13f34',1);
    mesa(102,138,58,158,'#562039','#a83931',1);
    mesa(744,143,53,170,'#61203a','#be452d',-1);
    mesa(834,169,113,153,'#451d34','#a03931',-1);
    const ground='#19152a';
    for (let j=0;j<2;j++) {
      const edge=[];
      for (let x=0;x<=960;x++) {
        const y=312 + j*39 + 19*cos((x-432)/141) - 26*field(x/93,j*7)-rand()*4;
        edge.push([x,y]);
        if(j && rand()<.36) path([[x-2,y+5],[x-3,y-rand()*11],[x+3,y+3]],null,0,true,ground);
      }
      path([...edge,[960,408],[0,408]],null,0,true,j?ground:'#351a32');
    }
    function cactus(x,y,s) {
      c.save(); c.translate(x,y); c.scale(s,s);
      c.strokeStyle=ground; c.lineCap='round';
      c.lineWidth=14;
      c.beginPath(); c.moveTo(0,0); c.lineTo(0,-136); c.stroke();
      c.lineWidth=10;
      c.beginPath(); c.moveTo(0,-51); c.quadraticCurveTo(25,-51,25,-70);
      c.lineTo(25,-96); c.moveTo(0,-79); c.quadraticCurveTo(-22,-79,-22,-94);
      c.lineTo(-22,-113); c.stroke(); c.restore();
    }
    cactus(65,331,1.44); cactus(130,328,.47);
    cactus(881,339,.88); cactus(918,352,.4);
    rect(0,332,960,76,gradient(c.createLinearGradient(0,332,0,408),'#100f1d00','#0c0b18'));
  }

  function paintedsky(t,name,n) {
    scenery('dusk',desertSky);
    const y=245+27*ease(t/12);
    glow(481,y,194,119,'#ffbc54b9');
    glow(481,y,81,78,'#ffdc72');
    disc(481,y,39,gradient(c.createLinearGradient(0,y-38,0,y+36),'#fffcdc','#ffe195'));
    for (let i=0;i<16;i++) {
      const x=1040*noise[i]+t*(1.8+noise[i+21]*3)-103;
      glow(x,194+66*noise[i+31],48+86*noise[i+67],2.5,'#ffe49d69');
    }
    scenery('valley',desertValley);
    glow(481,263,159,22,'#ffaf4358');
    for(let i=0;i<4;i++) {
      const x=319+10*i+5*t, h=216+5*sin(i*8+t*.62);
      const wing=1.5*sin(t*2.3+i);
      path([[x-4,h+wing],[x,h+1.5],[x+4,h+wing]],'#5f2942',1);
    }
    const sand='#fff1d6';
    logo(429,35,102,sand);
    c.save();
    c.shadowColor='#38173596'; c.shadowBlur=12;
    type('INTERMISSION',482,99,'500 14px Mono','#ffdeb1',4.4,'center');
    title(name,480,148,46,584,sand,'center');
    c.restore();
    type('UP NEXT IN   00:'+n,481,374,'500 15px Mono',sand,1.8,'center');
    for (const s of [-1,1]) {
      rect(480+s*111,368,s*59,1,'#ffbc7b9a');
      spark(480+s*180,368,5,'#ffce92');
    }
  }

  function islandChart() {
    const rand=makeRandom(277), umber='#563a24', sea='#a6b6a0', rust='#9f3924';
    rect(0,0,960,408,gradient(c.createLinearGradient(410,0,916,340),'#efdcac',sea,'#c1b887'));
    for(let x=18;x<960;x+=54) rect(x,0,.7,408,'#47341540');
    for(let y=12;y<408;y+=54) rect(0,y,960,.7,'#47341540');
    for(let i=0;i<32;i++) {
      const a=i*tau/32;
      path([[813,307],[813+1000*cos(a),307+1000*sin(a)]],'#4b3a233a',.7);
    }
    for(let i=0;i<640;i++) {
      const x=375+rand()*610,y=rand()*412;
      path([[x,y],[x+3,y+1],[x+6,y],[x+9,y+1],[x+12,y]],'#37605d64',.8);
    }
    // Ragged coastlines with two engraved depth contours.
    function island(x,y,w,h,rotation) {
      c.save(); c.translate(x,y); c.rotate(rotation);
      const coast=[];
      for(let i=0;i<180;i++) {
        const a=tau*i/180;
        const r=.91+.125*cos(3*a+x)+.08*sin(7*a)+.061*sin(15*a)+rand()*.086;
        coast.push([w*r*cos(a),h*r*sin(a)]);
      }
      c.lineJoin='round';
      for (const offset of [11,6]) {
        path(coast.map(([u,v])=>[u*(1+offset/w),v*(1+offset/h)]),'#47544897',.74,true);
      }
      path(coast,umber,1.7,true,'#deb978');
      c.clip();
      path(coast,'#9f6a3277',8,true,'#e7c889');
      for(let i=0;i<w*h*.12;i++) rect((rand()-.5)*w*2,(rand()-.5)*h*2,1.3,1,'#62361a42');
      c.restore();
    }
    island(782,100,125,92,-.38);
    island(590,88,49,33,.31);
    island(715,215,33,14,-.59);
    island(921,192,29,40,.28);
    island(474,250,75,110,.52);
    island(638,410,69,36,-.37);
    island(562,147,11,8,.24);
    island(757,202,8,6,0);
    for(const [x,y,s] of [[748,93,17],[765,91,24],[789,83,21],[809,77,13],[584,95,13],[602,96,19],[820,140,17]]) {
      path([[x-s,y],[x,y-s*1.5],[x+s,y]],umber,1.4);
      for(let i=1;i<6;i++) path([[x-i*s*.126,y-1.5*s+i*s*.19],[x+2,y-1.5*s+i*s*.23]],umber,.9);
    }
    type('Cape Aurelia',779,44,'italic 16px Georgia, serif',umber,0,'center');
    type('Twin Peaks',603,45,'italic 14px Georgia, serif',umber,0,'center');
    // Compass rose.
    c.save(); c.translate(813,307);
    disc(0,0,57,'#efcf8f',umber,1.2);
    disc(0,0,51,null,umber,.8);
    for(let i=0;i<64;i++) {
      c.rotate(tau/64);
      rect(-.52,51,1,5,umber);
    }
    for(let i=0;i<16;i++) {
      const r=i%2 ? 40 : i%4 ? 51 : 68;
      path([[0,0],[-7,-10],[0,-r],[7,-10]],umber,.8,true,'#fff1c8');
      path([[0,0],[0,-r],[7,-10]],null,0,true,i%4?umber:rust);
      c.rotate(PI/8);
    }
    disc(0,0,7,umber); disc(0,0,3,'#f7d483');
    type('N',0,-72,'bold 14px Georgia, serif',umber,0,'center');
    c.restore();
    rect(0,0,543,408,gradient(c.createLinearGradient(331,0,543,0),
      '#f1dbaa','#f1dbaae6','#f1dbaa00'));
    for(let i=0;i<265;i++) {
      const x=rand()*960,y=rand()*408;
      glow(x,y,rand()*107,rand()*50,rand()<.5?'#81470e0c':'#ffefbf1e');
    }
    for(let i=0;i<42000;i++) rect(rand()*960,rand()*408,rand()*2,1,'#58371420');
    for(const x of [446,682]) {
      rect(x-15,0,33,408,gradient(c.createLinearGradient(x-15,0,x+18,0),
        '#54240e00','#6137162e','#fff4c62b','#fff4c600'));
    }
    rect(0,0,960,408,gradient(c.createRadialGradient(440,221,222,440,221,582),
      '#50241000','#6329095e'));
  }

  const route = document.createElementNS('http://www.w3.org/2000/svg','path');
  route.setAttribute('d','M488 310 C555 259 625 380 671 310 C710 246 539 266 575 193 C605 138 637 199 616 215 C591 234 580 166 672 169 Q735 175 779 118');
  const distance=route.getTotalLength();
  const dashes=Array.from({length:Math.ceil(distance/15)},(_,i)=>{
    const p=route.getPointAtLength(i*15), q=route.getPointAtLength(i*15+7.5);
    return [[p.x,p.y],[q.x,q.y]];
  });

  function landfall(t,name,n) {
    scenery('chart',islandChart);
    const ink='#402819', rust='#952b1c';
    const tip=distance*ease(t/11.2);
    c.save();
    c.lineCap='round';
    dashes.forEach((dash,i)=>path(dash,i*15<tip?rust:'#61341b55',i*15<tip?3.3:1.8));
    const p=route.getPointAtLength(tip);
    disc(488,310,5,rust);
    disc(p.x,p.y,5.4,'#ffd891',rust,2.8);
    for(const sign of [-1,1]) {
      path([[779-15*sign,101],[779+sign*2,120],[779+sign*16,134],[779-2*sign,120]],rust,3.3,true,rust);
    }
    c.restore();
    logo(188,63,114,ink);
    type('Intermission',245,177,'bold italic 55px Georgia, serif',ink,-1,'center');
    for(const side of [-1,1]) {
      rect(245+13*side,210,151*side,1,ink);
      disc(245+side*164,210,2,ink);
    }
    spark(245,210,12,rust);
    type('UP NEXT IN   00:'+n,245,262,'500 15px Mono',rust,1.9,'center');
    title(name,245,310,31,375,ink,'center');
  }

  function moonBay() {
    const rand=makeRandom(1559);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,292),
      '#061321','#143b53','#37748b','#84b7b5'));
    for(const [x,y,r,k] of stars) if (y<200*k) disc(x,y,r*.9,'#c5e3dcbe');
    glow(707,178,300,276,'#80d7de94');
    disc(707,180,136,gradient(c.createLinearGradient(0,44,0,316),'#fff7d5','#e1f5d9','#8acbce'));
    for (let i=0;i<1120;i++) {
      const a=rand()*tau, r=rand()*125;
      disc(707+cos(a)*r,180+sin(a)*r,rand()*11,'#43748d0a');
    }
    for (let i=0;i<120;i++) {
      const x=rand()*1030,y=117+rand()*164;
      glow(x,y,44+rand()*176,rand()*11,'#2561893a');
    }
    for(const s of [-1,1]) {
      const edge=[];
      for(let x=0;x<280;x++) {
        const y=300-(280-x)*(.21+field(x/61,8+s)*.58)-rand()*6;
        edge.push([704+s*(377-x),y]);
      }
      path([...edge,[704+s*97,304],[704+s*377,304]],null,0,true,'#103348');
    }
    rect(0,293,960,115,gradient(c.createLinearGradient(0,293,0,408),
      '#27647a','#11364b','#071320'));
    glow(707,295,216,121,'#7bb8ae9c');
    for(let i=0;i<1300;i++) {
      const x=rand()*960,y=293+rand()*115;
      rect(x,y,rand()*44,rand()*2,rand()<.5?'#050b1e77':'#98e8e633');
    }
    rect(0,0,604,408,gradient(c.createLinearGradient(335,0,583,0),
      '#051220','#061727f0','#06172799','#0d263800'));
  }

  function blacksail(t,name,n) {
    scenery('moonbay',moonBay);
    const hull='#071323', cord='#273745', cream='#ffedbe';
    function shape(d,color=hull) {
      c.fillStyle=color; c.fill(new Path2D(d));
    }
    c.save();
    c.translate(714-1.85*t,295+2.2*sin(t*1.5));
    c.rotate(.018*sin(1.48*t+.6));
    // Standing rigging, bowsprit and three masts.
    path([[-154,-62],[-89,-31]],hull,4);
    path([[-152,-63],[-73,-190],[3,-246],[83,-165],[127,-52]],cord,1.2);
    path([[-148,-59],[3,-224],[128,-48]],cord,.95);
    shape('M-141 -63 L-81 -174 Q-108 -127 -104 -74 Z');
    for (const [x,h,w] of [[-73,190,72],[83,165,57],[3,246,97]]) {
      path([[x,0],[x,-h]],hull,4);
      for (let j=-3;j<=3;j++) path([[x,-h*.62],[x+j*9,-24]],cord,.9);
      for (let j=0;j<3;j++) {
        const y=-h+23+j*h*.24, ht=h*.224, width=w*(.63+j*.195);
        const left=x-width/2, right=x+width/2;
        path([[left-6,y],[right+5,y-4]],hull,3.1);
        const billow=12+2.5*sin(t*1.45+j);
        shape(`M${left} ${y} Q${left-billow} ${y+ht*.57} ${left-1} ${y+ht}
          Q${x-2} ${y+ht-14} ${right} ${y+ht-4}
          Q${right-9} ${y+ht*.44} ${right} ${y-4}Z`,
          gradient(c.createLinearGradient(left,y,right,y),'#233647','#081524','#102133'));
        for(let k=1;k<5;k++) {
          const u=left+width*k/5;
          c.beginPath(); c.moveTo(u,y+1-k*.8); c.quadraticCurveTo(u-10,y+ht*.5,u,y+ht-9);
          c.strokeStyle='#9fceca23'; c.lineWidth=.85; c.stroke();
        }
      }
      const f=sin(2*t+x)*3;
      shape(`M${x} ${-h} q-14 ${-4+f} -31 3 l-14 -2 9 6 -11 6 q25 ${3-f} 47 -1Z`,
        x===3?'#892e26':hull);
    }
    // A small skull and crossed bones on the mainsail.
    c.save(); c.translate(0,-148); c.rotate(-.07);
    for (const s of [-1,1]) {
      path([[-15*s,6],[15*s,19]],cream,2.5);
      disc(15*s,19,2,cream); disc(-15*s,6,2,cream);
    }
    disc(0,-4,10,cream);
    rect(-6,1,12,8,cream);
    for(const s of [-1,1]) disc(s*4,-3,2.8,hull);
    path([[-1.5,3],[0,0],[1.5,3]],null,0,true,hull);
    c.restore();
    shape('M-126 -51 Q-83 -33 -49 -38 L52 -41 L72 -57 L129 -60 L120 -12 L89 7 L-74 7 Q-108 -4 -126 -51Z');
    path([[-117,-41],[-72,-30],[61,-32],[75,-49],[126,-52]],'#9d7245',1.8);
    for(let x=-87;x<100;x+=16) rect(x,-22,7,4,'#7f6042');
    for(let x=78;x<122;x+=9) {
      rect(x,-44,5,8,cream);
      glow(x,-40,13,15,'#ffad487a');
    }
    c.restore();
    for(let i=0;i<92;i++) {
      const x=550+noise[i]*267+8*sin(t*1.7+i), y=301+noise[100+i]*92;
      rect(x,y,7+noise[200+i]*41,1.2,i%3?'#a1e6e656':'#080e20b0');
    }
    for(let i=0;i<10;i++) {
      const x=788-1.85*t+12*sin(i*28+t);
      rect(x,301+i*4,11+9*sin(i+t),1.3,'#ffcc806e');
    }
    logo(64,57,110,cream);
    type('Intermission',60,178,'63px Georgia, serif',cream,-1);
    rect(65,215,369,1,'#96bdc3');
    rect(65,214,369*(1-t/12),2,cream);
    spark(65+369*(1-t/12),215,8,cream);
    type('UP NEXT IN   00:'+n,65,268,'500 15px Mono','#a0d4da',1.5);
    title(name,64,319,31,396,white);
  }

  function jungleRuins() {
    const rand=makeRandom(422), moss='#4b602b';
    rect(0,0,960,408,gradient(c.createRadialGradient(643,81,12,643,81,510),
      '#fff6b9','#cfce78','#679260','#1c5448','#082727'));
    // Layers of distant jungle recede into a sunlit gorge.
    for(let i=0;i<4;i++) {
      const color=['#9eae64','#71915c','#3c7450','#225b45'][i];
      for(let x=250;x<990;x+=4) {
        const y=96+57*i+96*cos((x-697)*.011)+field(x/34,31*i)*64;
        rect(x,y,5,408,color);
        for (let k=0;k<12;k++) {
          const r=rand()*11;
          disc(x+rand()*23,y-rand()*32,r,color);
        }
      }
    }
    glow(635,253,311,116,'#c4dda78a');
    for (let i=0;i<53;i++) {
      glow(400+rand()*540,221+rand()*101,42+rand()*103,2+rand()*11,'#e2f4c932');
    }
    c.save(); c.translate(692,0);
    // Individual weathered stones and trailing creepers on the stepped facade.
    function blocks(x,y,w,h,count,lit) {
      const step=w/count;
      for(let j=0;j<count;j++) {
        const a=x+j*step, v=y+rand()*1.8;
        rect(a,v,step,h,'#283e2b');
        rect(a+1,v,step-1.8,h-1,lit?'#97924e':'#636d45');
        rect(a+1,v,step-2,2,lit?'#dcc36f':'#9ba260');
        rect(a+1,v+2,step*.18,h-2,'#b1ab5d67');
        rect(a+step-4,v+1,4,h-1,'#253921a0');
        for (let i=0;i<22;i++) rect(a+rand()*step,v+rand()*h,rand()*4,rand()*3,'#1c311d49');
      }
    }
    function ivy(x,y,h) {
      for (let j=0;j<h;j+=2.5) {
        const u=x+sin(j*.16)*2;
        disc(u,y+j,rand()*2+1.1,'#1f4526');
        disc(u+rand()*6-3,y+j,rand()*3,j%5===0?'#859a39':moss);
      }
    }
    for (let i=0;i<6;i++) {
      const w=84+18*i, y=182+i*22;
      blocks(-w,y,w*2,23,9+i*2,false);
      blocks(-w-4,y,2*w+8,6,8+i,true);
      for (let j=0;j<18;j++) ivy((rand()-.5)*w*2,y,rand()*34);
    }
    rect(-76,124,152,113,'#233725');
    for(let j=0;j<6;j++) blocks(-77,122+j*18,154,18,8,false);
    rect(-25,149,50,81,'#0a221c');
    for (const dir of [-1,1]) {
      c.save(); c.scale(dir,1);
      for(let j=0;j<5;j++) blocks(26,145+j*17,21,17,1,true);
      blocks(22,217,30,11,1,true);
      for(let j=0;j<4;j++) blocks(59,132+j*23,17,23,1,true);
      for(let j=0;j<12;j++) ivy(47+rand()*37,126,rand()*85);
      c.restore();
    }
    blocks(-86,115,172,14,6,true);
    blocks(-66,103,132,12,6,false);
    blocks(-58,94,116,9,5,true);
    blocks(-39,81,78,13,3,false);
    blocks(-27,73,54,9,2,true);
    blocks(-49,136,98,13,5,true);
    disc(0,128,21,'#424c2a','#e5cc7a',2);
    disc(0,128,15,'#b59644','#6f702a',2);
    for(let i=0;i<12;i++) {
      const a=i*PI/6;
      path([[9*cos(a),128+9*sin(a)],[15*cos(a),128+15*sin(a)]],'#624c24',1.7);
    }
    disc(0,128,7,'#ffdc7f');
    for(let i=0;i<34;i++) {
      const x=(rand()-.5)*141;
      if (Math.abs(x)>22) ivy(x,Math.abs(x)>54?114:96,rand()*41);
    }
    for (let j=0;j<15;j++) {
      const w=29+j*3.25,y=227+j*6.4;
      rect(-w,y,2*w,7,'#3b4a2d'); rect(-w,y,2*w,2,'#bfae62');
      for(let i=0;i<8;i++) rect((rand()-.5)*w*2,y,rand()*7,4,'#78804b99');
    }
    glow(-42,176,121,169,'#ffcb5544');
    c.restore();
    // Frame the clearing with trees, dangling vines and broad leaves.
    for (let i=0;i<3;i++) {
      const color=['#1c5136','#123d2d','#07271f'][i];
      for (let j=0;j<205;j++) {
        const x=rand()*960;
        const h=max(0,Math.abs(x-684)-78);
        const y=310+38*i+rand()*39-.24*h;
        disc(x,y,rand()*32+7,color);
        if(h>74) disc(x,rand()*h*.45-i*20,rand()*37,color);
      }
    }
    for (let j=0;j<51;j++) {
      const x=349+rand()*651;
      if (x<546 || x>807) {
        const h=rand()*157+24;
        path([[x,0],[x+6,h*.67],[x+5,h]],'#0a3021',1.7);
        for(let k=0;k<h;k+=5) disc(x+rand()*9,k,rand()*4,'#184127');
      }
    }
    rect(0,308,960,100,gradient(c.createLinearGradient(0,308,0,408),'#05171600','#041611'));
    for (let i=0;i<78;i++) {
      c.save();
      c.translate(rand()*1030,420); c.rotate(rand()*2-1);
      const s=.36+rand()*.87; c.scale(s,s);
      c.fillStyle=rand()>.6?'#0a211a':'#061712';
      c.fill(new Path2D('M0 0 Q-41 -53 0 -116 Q35 -63 0 0Z'));
      path([[0,0],[-5,-79]],'#48692a75',.9);
      c.restore();
    }
    rect(0,0,592,408,gradient(c.createLinearGradient(230,0,592,0),
      '#041b1afa','#061c19ed','#0c291e9e','#0b281c00'));
  }

  function sunvault(t,name,n) {
    scenery('jungle',jungleRuins);
    c.save();
    c.globalCompositeOperation='lighter';
    for (let i=0;i<23;i++) {
      const x=606+noise[i]*153;
      const end=x-108-noise[112+i]*141+17*sin(.45*t+i*.14);
      const width=7+42*noise[3*i];
      path([[x,0],[x+width*.32,0],[end+width,337],[end,337]],null,0,true,
        gradient(c.createLinearGradient(x,0,end,337),'#fff0a511','#ffe4a20a','#ffd47000'));
    }
    glow(692,128,23,24,'#ffcd5854');
    glow(692,128,49,1.5,'#ffce579b');
    // One ray of the sun carving dims with each passing second.
    for (let i=0;i<12;i++) {
      const a=i*PI/6-PI/2;
      c.globalAlpha=clamp(12-t-i);
      path([[692+9*cos(a),128+9*sin(a)],[692+15*cos(a),128+15*sin(a)]],
        '#ffe492',1.8);
    }
    for (const [x,y,r,k] of stars.slice(0,99)) {
      const px=467+x*.49+8*cos(t*k), py=(y+389-t*(2+4*r))%382;
      c.globalAlpha=.33+.24*cos(t*1.4+x);
      disc(px,py,.3+1.2*r,'#ffdb7b');
    }
    c.restore();
    logo(67,61,108,'#ffe4a4');
    type('INTERMISSION',67,151,'500 15px Mono','#ffe4a4',4.5);
    title(name,65,215,44,405,'#fff9e3');
    for (const s of [0,1]) {
      const x=68+365*s;
      path([[x-4,283],[x,279],[x+4,283],[x,287]],null,0,true,'#edc875');
    }
    rect(69,283,364,1,'#7b8457'); rect(69,282,364*(1-t/12),2,'#e2bc69');
    type('UP NEXT IN   00:'+n,67,329,'500 16px Mono','#f9e6bc',1.65);
  }

  function paintPanel(d, fill, edge, width = 1) {
    const panel = new Path2D(d);
    c.fillStyle = fill;
    c.fill(panel);
    if (edge) { c.lineWidth = width; c.strokeStyle = edge; c.stroke(panel); }
    return panel;
  }

  function nightCity() {
    const rand = makeRandom(917);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,260),'#090b25','#2c3278','#b865a7'));
    glow(665,206,206,156,'#64e6ff');
    for (let layer=0;layer<3;layer++) {
      for (let x=180;x<960;) {
        const w=15+rand()*48, y=172-rand()*(82+layer*29)-Math.abs(685-x)*.48+layer*32;
        const accent=rand()>.45?'#38c6ff':'#ff4594';
        rect(x,y,w,265-y,['#49468b','#232964','#111538'][layer]);
        rect(x,y,w*.2,260-y,'#03051b73');
        rect(x+5,y-13,.8,14,'#35376a');
        if (rand()<.4) disc(x+5,y-13,1,'#ff678c');
        for(let j=y+5;j<230;j+=7) {
          for(let i=4;i<w-4;i+=6)
            if (rand()<.39) rect(x+i,j,3,2,rand()<.4?accent+'99':'#b4cfff4a');
        }
        if(rand()<.55) {
          const a=x+w*.68;
          rect(a,y+5,3,78,accent);
          glow(a,y+45,29,105,accent+'8c');
          rect(a,y+5,1,78,white);
        }
        x+=w+rand()*7;
      }
    }
    glow(708,190,260,155,'#39b5ffd9');
    rect(0,236,960,172,gradient(c.createLinearGradient(0,236,0,408),'#6867a7','#201d48','#06071a'));
    for (const s of [-1,1]) {
      c.save(); c.translate(690,236); c.scale(s,1);
      const neon=s<0?'#38d9ff':'#fd5898';
      paintPanel('M0 0 L530 -94 V78 Z','#13142f');
      for (const y of [-73,-44,-36,40]) path([[0,0],[530,y]],neon,2);
      path([[0,0],[530,315]],'#767daf',3);
      for(let i=0;i<7;i++) {
        const x=490*.72**i;
        path([[x,0],[x,-x*.52],[x*.88,-x*.59],[x*.73,-x*.59]],'#10112c',x*.009);
        rect(x*.72,-x*.59,x*.16,x*.012,white);
        glow(x*.79,-x*.59,x*.23,x*.1,neon+'bf');
        glow(x*.84,130,32,145,neon+'45');
      }
      c.restore();
    }
    for(let i=0;i<4200;i++)
      rect(310+650*rand(),238+170*rand(),1+rand()*14,.6,rand()<.5?'#00002142':'#9395ff26');
  }

  function nightrun(t,name,n) {
    scenery('nightCity',nightCity);
    const x=698+6*sin(.78*t), y=226+.65*sin(5*t);
    for(const side of [-1,1]) {
      const neon=side<0?'#50dfff':'#ff519f';
      for(let i=0;i<6;i++) {
        const u=((i+t*1.65)%6/6)**2;
        path([[690+side*365*u,236-29*u],[690+side*440*u,236-35*u]],neon,3*u);
        path([[690+side*314*u,236+248*u],[690+side*424*u,236+335*u]],'#cedcff85',9*u);
      }
      glow(x+side*113,310,85,138,'#ff124f9e');
      for(const [a,b,r,k] of stars.slice(0,240)) {
        const v=(b/360+t*.61)%1;
        c.globalAlpha=(1-v)*.44;
        rect(x+side*(84+a*.06+v*23),302+111*v,r*14,1+k,'#ff3866');
      }
      c.globalAlpha=1;
    }
    glow(x,300,220,30,'#000010');
    c.save(); c.translate(x,y);
    const paint=gradient(c.createLinearGradient(-166,0,166,0),'#42c7ff','#344eb1','#151938','#484192','#ef54b5');
    paintPanel('M-149 -15 Q-125 -78 -94 -85 Q0 -96 94 -85 Q125 -78 149 -15Z',paint,'#babdff',2);
    const glass=paintPanel('M-126 -28 L-97 -73 Q-90 -85 0 -84 Q90 -85 97 -73 L126 -28Z',
      gradient(c.createLinearGradient(0,-84,0,-27),'#090e29','#263472','#070d20'));
    c.save(); c.clip(glass);
    for(let i=0;i<4;i++) {
      const a=(i*103+t*68)%412-185;
      path([[a,-91],[a-55,-26]],i%2?'#ff8ae138':'#74baff39',i%2?12:28);
    }
    for(let i=0;i<7;i++) rect(-125,-72+i*6,250,.65,'#080d28ab');
    c.restore();
    for(const s of [-1,1]) {
      c.save(); c.scale(s,1);
      paintPanel('M115 -41 L139 -53 Q167 -56 160 -45 L129 -39Z',paint);
      paintPanel('M79 -25 L86 -59 H97 L100 -22Z','#030616','#5d6fba');
      paintPanel('M114 14 H166 V76 Q165 83 121 79Z','#030413');
      c.restore();
    }
    paintPanel('M-165 -66 Q0 -61 165 -66 L154 -54 Q0 -50 -154 -54Z','#060721','#8084cb');
    paintPanel('M-169 51 L-164 -16 Q-161 -33 -132 -34 Q0 -40 132 -34 Q161 -33 164 -16 L169 51 L150 64 H-150Z',paint);
    paintPanel('M-164 -18 Q0 -28 164 -18 L151 18 H-151Z','#09091f');
    paintPanel('M-165 23 L-65 29 L-48 17 H48 L65 29 L165 23 L153 48 H-153Z','#101538');
    paintPanel('M-170 54 L-121 37 L-56 43 L-46 49 H46 L56 43 L121 37 L170 54 L164 65 L96 61 L75 72 H-75 L-96 61 L-164 65Z','#030412');
    for(const s of [-1,1]) {
      c.save(); c.scale(s,1);
      const rim=s<0?'#84f4ff':'#ff7ac6';
      path([[0,-25],[137,-28],[158,-23],[164,-13]],rim,1.8);
      path([[165,20],[114,23],[70,22]],rim,1.4);
      for(const a of [87,128]) {
        glow(a,-2,62,47,'#fa0242d9');
        disc(a,-2,16,'#4f001f','#ff1746',5);
        disc(a,-2,15,null,'#ffb7b1',1.6);
        disc(a,-2,9,'#960524','#ff2942',1);
        glow(a,-2,73,5,'#ff2b586f');
      }
      disc(120,52,13,'#161426','#676682',2);
      disc(120,52,10,'#020214');
      rect(130,32,25,2,'#ff2858');
      c.restore();
    }
    rect(-26,-50,52,2,'#ff2359');
    logo(-30,-8,60,'#d8defa');
    rect(-40,19,80,26,'#cbedff');
    type('00:'+n,0,39,'bold 20px Mono','#060e2f',1,'center');
    c.restore();
    rect(0,0,570,408,gradient(c.createLinearGradient(230,0,558,0),'#06081c','#07081de6','#08091d00'));
    logo(63,57,115,white);
    c.save(); c.transform(1,0,-.17,1,28,0);
    type('INTERMISSION',58,182,'700 63px Oswald',white,1);
    c.restore();
    rect(64,211,364,2,'#282948');
    rect(64,211,364*(1-t/12),2,gradient(c.createLinearGradient(64,0,428,0),sky,'#ff5498'));
    type('UP NEXT',64,263,'500 16px Mono',sky,3);
    title(name,63,318,38,425,white);
  }

  function formulaCar() {
    const carbon='#101017', black='#07070a', ruby='#9c0918', scarlet='#ff3828';
    const body = gradient(c.createLinearGradient(0,-46,0,46),ruby,scarlet,'#ec1518','#c80d19','#660513');
    const rubber=gradient(c.createLinearGradient(0,-20,0,20),'#08080a','#39363a','#242327','#0b0a0d');
    const shadow=gradient(c.createLinearGradient(-110,0,105,0),black,'#1c1d20',black);
    glow(-16,7,237,101,'#000000');
    rect(-170,-6,338,20,'#030308');
    for(const side of [-1,1]) {
      c.save(); c.scale(1,side);
      // Floor, control arms and the two wing assemblies.
      paintPanel('M-184 0 L-163 37 L-102 35 L-98 69 H53 L72 53 L83 25 L128 10 V0Z',shadow,'#343338');
      path([[-95,65],[41,65],[66,47]],'#b60d16',2);
      for(const [a,b] of [[94,145],[113,151],[165,143],[172,149],[-81,-134],[-156,-135]]) {
        path([[a,6],[b,59]],black,6);
        path([[a,6],[b,59]],'#57545b',.8);
      }
      paintPanel('M175 0 L171 66 L165 76 H203 Q217 63 218 0Z',carbon,'#020203');
      paintPanel('M205 0 L194 68 H203 Q211 44 213 0Z',scarlet);
      for(let j=0;j<3;j++)
        path([[178+9*j,4],[176+9*j,31],[168+9*j,69]],'#656067',1.6);
      rect(167,72,39,4,scarlet);
      rect(-195,0,22,35,black);
      rect(-208,0,43,45,carbon);
      rect(-210,42,46,4,scarlet);
      rect(-171,0,4,40,ruby);
      for(const [x,w] of [[-134,59],[139,53]]) {
        c.save(); c.translate(x,57);
        c.beginPath(); c.roundRect(-w/2+3,-18,w+6,41,8); c.fillStyle='#0000009c'; c.fill();
        c.beginPath(); c.roundRect(-w/2,-19,w,38,6); c.fillStyle=rubber; c.fill();
        rect(-w/2+4,14,w-8,1.6,'#e9ae4a');
        rect(-w/2+4,-16,w-8,1,'#c79748');
        rect(-w/2+2,-10,w-4,3,'#ffffff0a');
        c.restore();
      }
      paintPanel('M-142 0 L-94 18 Q-59 27 -34 47 Q-10 59 33 49 L54 34 L44 0Z',body);
      paintPanel('M-91 19 Q-31 40 37 32 L51 38 Q17 57 -30 47Z',side<0?scarlet:'#d60a11');
      paintPanel('M31 48 L42 34 L51 37 L44 45Z',black);
      for(let i=0;i<8;i++) path([[-52+7*i,30+i],[-41+7*i,35+i]],'#680714',2.4);
      path([[43,14],[53,42]],black,3);
      paintPanel('M49 46 L49 34 L54 30 L56 44Z',scarlet);
      path([[-145,6],[-67,16],[-27,25],[44,20],[85,11],[184,6]],'#ffb389',1.6);
      c.restore();
    }
    paintPanel('M-157 0 Q-76 -26 31 -21 Q69 -19 90 -12 L192 -8 Q212 0 192 8 L90 12 Q69 19 31 21 Q-76 26 -157 0Z',body);
    paintPanel('M-146 0 Q-69 -14 -24 -11 V11 Q-69 14 -146 0Z',ruby);
    path([[-150,0],[-39,0]],scarlet,2);
    paintPanel('M-28 0 Q-29 -22 22 -16 Q64 0 22 16 Q-29 22 -28 0Z',black,'#fb5b40',2);
    disc(5,0,11,'#ffba34','#9b510f');
    disc(3,-1,8,'#ffeb9e');
    paintPanel('M8 -10 Q24 0 8 10 Q14 0 8 -10Z','#1c2f49');
    c.beginPath(); c.ellipse(9,0,24,16,0,-1.91,1.91);
    c.strokeStyle='#39383b'; c.lineWidth=4; c.stroke();
    path([[32,0],[50,0]],carbon,4);
    path([[55,-6],[137,-5],[190,-3]],'#ff8470',1.7);
    type('01',60,6,'700 17px Outfit',white,0);
    c.save(); c.translate(-185,0); c.rotate(PI/2);
    logo(-34,-7,68,white); c.restore();
    rect(-214,-5,3,10,'#fc150a');
  }

  function apex(t,name,n) {
    scenery('asphalt',()=>{
      const rand=makeRandom(728);
      rect(0,0,960,408,'#353639');
      for(let i=0;i<56000;i++)
        rect(350+rand()*610,rand()*408,rand()*1.6,.8,rand()<.5?'#00000739':'#e4ebff1f');
    });
    c.save(); c.translate(681,200); c.rotate(-.606);
    for(const y of [-75,42]) rect(-580,y,1130,60,
      gradient(c.createLinearGradient(0,y,0,y+60),'#11111600','#11111659','#11111600'));
    rect(-600,107,1200,350,'#134448');
    rect(-600,103,1200,5,'#fcf6e1');
    rect(-600,112,1200,44,'#dfd8cd');
    for(let i=-6;i<=6;i++){
      const x=i*116-t*208%116;
      rect(x,112,58,44,'#ca231f');
      rect(x,112,2,44,'#301a1659');
    }
    for(let i=0;i<5;i++) rect(-600,117+i*8,1200,2,'#40131118');
    rect(-600,150,1200,6,'#240f1248');
    rect(-600,164,1200,2,'#ffffff7a');
    for(const [a,b,r,k] of stars.slice(0,155)) {
      rect((a+1000-t*220%1000)%1000-500,b-232,15+55*r,.4+k,k>.5?'#0808084f':'#fffcea21');
    }
    c.translate(5*sin(.92*t),4*cos(.69*t));
    formulaCar();
    c.restore();
    rect(0,0,560,408,gradient(c.createLinearGradient(245,0,545,0),'#101013','#111115e8','#11111500'));
    logo(63,54,112,white);
    c.save(); c.transform(1,0,-.18,1,28,0);
    type('INTERMISSION',58,177,'700 62px Oswald',white,.4);
    for(let i=0;i<12;i++) rect(69+i*31,200,27,6,i<12-t?'#fc3a2c':'#38393e');
    c.restore();
    type('UP NEXT',64,262,'600 16px Mono','#dfdfe2',2);
    type('00:'+n,203,262,'700 22px Mono','#ff5c49',1);
    title(name,63,318,37,390,white);
  }

  function highwayWheel(t,x) {
    c.save(); c.translate(x,0);
    disc(0,0,35,'#100e15','#342022',1.5);
    disc(0,0,30,null,'#533737',.8);
    disc(0,0,24,'#2c2122','#c88e60',2);
    disc(0,0,19,'#140f14','#fff3c4',1);
    c.rotate(t*4.2);
    for(let i=0;i<5;i++) {
      c.rotate(tau/5);
      paintPanel('M-5 0 L-2 -18 H2 L5 0Z','#a57559');
      path([[0,0],[1,-18]],'#ffdaa0',1.7);
    }
    disc(0,0,7,'#513634','#ffd59a',1.6);
    disc(0,0,3,'#ffe0a5');
    c.restore();
    glow(x,21,19,4,'#ffcb8caa');
  }

  function muscleCar(t) {
    const trim='#ffda96', dark='#291421';
    const metal=gradient(c.createLinearGradient(0,-65,0,17),'#ffad4d','#bc4926','#642431','#a74223','#37111e');
    glow(0,33,266,12,'#160d18');
    paintPanel('M-226 2 L-237 -43 L-200 -53 L-69 -98 Q-32 -102 14 -96 L92 -59 L224 -48 L229 -4 L189 9 L-201 10Z','#170e18');
    highwayWheel(t,-145);
    highwayWheel(t,144);
    c.translate(0,sin(t*4)*.6);
    paintPanel('M-237 -49 L-196 -54 Q-119 -84 -72 -99 Q-39 -104 11 -99 Q29 -97 94 -61 L132 -61 L141 -57 Q216 -56 230 -48 L226 -22 L235 -21 L223 3 L185 10 Q182 -43 144 -41 Q100 -40 103 14 H-104 Q-103 -41 -144 -42 Q-187 -43 -187 6 L-227 0 L-235 -22Z',metal,'#6f2820',1);
    paintPanel('M-138 -57 L-67 -93 Q-40 -98 10 -93 L83 -57Z',
      gradient(c.createLinearGradient(-103,-83,83,-51),'#602e2b','#211527','#49202a','#f58437'),trim,1.7);
    paintPanel('M-85 -57 L-62 -95 H-52 L-70 -57Z',dark);
    path([[-68,-56],[-50,-94]],trim,2);
    path([[14,-92],[47,-57]],'#d6884c',1.3);
    for(let i=0;i<5;i++) path([[-161+i*6,-59],[-148+i*6,-68]],'#562028',2.7);
    paintPanel('M-239 -48 L-196 -54 L-114 -81 L-173 -55 L-81 -55 L-64 -49 L206 -51 L228 -48 L150 -44 L-66 -39 L-101 -47 L-232 -41Z','#f88636');
    path([[-236,-48],[-194,-54],[-73,-99],[-49,-101],[11,-99],[29,-93],[94,-61],[132,-61],[141,-57],[207,-54],[230,-48]],trim,2);
    path([[-236,-40],[-101,-46],[-67,-39],[225,-48]],'#ffbf65',1.2);
    path([[-71,-54],[-83,-34],[-79,5],[75,5],[81,-32],[74,-54]],'#40111d',1);
    paintPanel('M-99 -35 L-87 -30 L-89 -7 L-99 -11Z','#2d1420','#cc5e31');
    for(let i=0;i<3;i++) rect(-97,-29+i*6,7,2,'#bd5d37');
    rect(-62,-35,17,3,trim);
    paintPanel('M47 -51 L47 -61 L57 -65 L66 -62 L65 -56 H54 L53 -51Z',dark,'#f5ae6b');
    rect(-102,8,204,2.7,'#e2995c');
    rect(-104,13,206,2,'#5e3932');
    rect(-239,-20,42,6,'#bb7961');
    rect(-240,-20,42,2,trim);
    rect(194,-23,41,6,'#c89871');
    rect(194,-23,41,2,trim);
    rect(-238,-40,7,16,'#ff441e');
    rect(221,-44,8,13,'#fffbc0');
    glow(225,-38,35,23,'#ffc242');
    glow(260,-36,74,9,'#ffe2978a');
    glow(-236,-30,24,16,'#ff4f1ad6');
    const glint=108+64*sin(t*.74);
    glow(glint,-44,70,4,'#fffaaaac');
    glow(glint,-44,12,9,'#ffefb4');
  }

  function fastback(t,name,n) {
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,320),'#6d3950','#ec7543','#ffd070','#e76532'));
    glow(729,156,318,258,'#ffca54');
    disc(729,153+t*.75,80,'#fff2b0');
    glow(729,158,127,125,'#fffcc885');
    for(const [a,b,r,k] of stars.slice(0,95))
      glow(a-1.3*t,b*.47,18+103*r,1.3+k*5,k>.5?'#ffc67552':'#bb474524');
    for(let i=0;i<4;i++) {
      const pts=[[0,320]];
      for(let x=0;x<=966;x+=3) {
        const u=x+(2+i*i*1.6)*t;
        pts.push([x,150+i*32+24*sin(u*.012+i*7)+11*sin(u*.029+i)+field(u*.043,i+1)*13]);
      }
      path([...pts,[966,320]],null,1,true,['#da683f','#a14238','#6e2c36','#381c2b'][i]);
    }
    glow(731,192,315,113,'#ffae4a94');
    rect(0,290,960,118,gradient(c.createLinearGradient(0,290,0,408),'#4c2427','#2d1723','#130f19'));
    rect(0,293,960,2,'#e07a3c');
    for(const [a,b,r,k] of stars.slice(0,250)) {
      rect((a+3000-t*(95+b*.27))%1000-40,297+b*.32,12+42*r,.6+k,k>.5?'#100c164d':'#ec894520');
    }
    for(let i=-1;i<=4;i++) rect(290*i-t*206%290,370,174,5,'#b56132');
    c.save(); c.translate(688+8*sin(t*.64),291); muscleCar(t); c.restore();
    rect(0,0,590,408,gradient(c.createLinearGradient(100,0,574,0),'#1d101c','#28111eef','#301421b3','#39122100'));
    const cream='#fff1ce', gold='#ffc37c';
    logo(64,61,114,cream);
    type('Intermission',60,176,'italic bold 61px Georgia, serif',cream,-2);
    rect(64,209,335,1,'#ffc37c70');
    rect(64,208,335*(1-t/12),2,gold);
    type('UP NEXT IN   00:'+n,64,260,'500 16px Mono',gold,1.9);
    title(name,62,317,38,387,cream);
  }

  // General intermissions
  function velvet(t,name,n) {
    const gold='#f8cc85', cream='#fff0d1';
    rect(0,0,960,408,'#130711');
    glow(480,89,479,468,'#681726');
    for(const [x,y,r,k] of stars.slice(0,165)) {
      c.globalAlpha=.22+.18*sin(x+t);
      disc(x,400-(y+t*(1+4*k))%400,r*1.45,gold);
    }
    c.globalAlpha=1;
    for(const s of [1,-1]) {
      c.save();
      c.translate(s===1?0:960,0); c.scale(s,1);
      c.translate(-9*sin(t*.37)-12*ease(t/12),0);
      scenery('curtain',curtain);
      c.restore();
    }
    function curtain() {
      // Sweep the velvet folds into a narrow gold tieback.
      for(let i=0;i<8;i++) {
        c.save();
        const a=i*44-38, b=i*17-32, d=i*26-42;
        const panel='M'+a+' -30 Q'+(a*.83)+' 169 '+b+' 263 Q'+(b+40)+' 346 '+d+' 440 h70 Q'+(b+75)+' 346 '+(b+36)+' 263 Q'+(a*.83+69)+' 169 '+(a+80)+' -30Z';
        const p=paintPanel(panel,'#360514');
        c.clip(p);
        for(let y=0;y<408;y+=2) {
          const v=(y+30)/293;
          const x=y<263?a*(1-v)**2+2*a*.83*v*(1-v)+b*v*v:b+(d-b)*((y-263)/177)**.67;
          const w=y<263?80-44*v:36+.19*(y-263);
          rect(x-10,y,110,2,gradient(c.createLinearGradient(x,0,x+w,0),
            '#380012','#9a0a24','#d12639','#8e0c25','#350112','#1c0610'));
        }
        c.restore();
      }
      for(let j=0;j<3;j++) path([[0,240+j*4],[58,256+j*4],[121,261+j*4]],gold,2.7);
      path([[116,264],[136,274],[143,311]],'#c78440',3);
      disc(143,312,6,gold);
      paintPanel('M143 313 Q128 332 135 350 L159 347 Q146 334 143 313',gold);
      glow(6,420,330,230,'#13000fba');
    }
    logo(424,54,112,gold);
    type('Intermission',480,180,'italic 75px Georgia, serif',cream,-2,'center');
    for(const s of [-1,1]) path([[480+s*15,211],[480+s*159,211]],gold,.9);
    spark(480,211,11,gold);
    type('UP NEXT IN   00:'+n,480,256,'500 16px Mono',gold,2,'center');
    title(name,480,312,39,590,cream,'center');
  }

  function admitone(t,name,n) {
    const dark='#102a33', paper='#ffe5b6', coral='#ff6948';
    rect(0,0,960,408,dark);
    for(let i=-5;i<27;i++) path([[i*45+t*2,0],[i*45-230+t*2,408]],'#234149',1.25);
    c.translate(480,204+3*sin(t*.52)); c.rotate(-.028+.006*cos(t*.48)); c.translate(-480,-204);
    const ticket='M64 51 H652 A15 15 0 0 0 682 51 H896 V173 A31 31 0 0 0 896 235 V357 H682 A15 15 0 0 0 652 357 H64 V235 A31 31 0 0 0 64 173Z';
    c.save(); c.translate(1,11); paintPanel(ticket,'#06191f'); c.restore();
    c.clip(paintPanel(ticket,paper));
    rect(667,51,231,306,coral);
    c.setLineDash([6,5]); path([[667,66],[667,342]],dark,1.5); c.setLineDash([]);
    for(let i=0;i<12;i++) {
      disc(64,60+i*26,4.5,dark); disc(896,60+i*26,4.5,dark);
      rect(701+i*12.4,295,9,13,i<12-t?dark:'#b63f30');
    }
    logo(122,83,103,dark);
    type('ADMIT ONE',621,104,'500 16px Mono',dark,3,'right');
    rect(122,120,500,2,dark);
    type('INTERMISSION',118,211,'700 83px Oswald',dark,.6);
    rect(122,231,500,5,dark);
    type('UP NEXT',122,268,'500 15px Mono',red,3);
    title(name,121,303,34,500,dark);
    type('SECONDS',774,124,'500 16px Mono',dark,3,'center');
    type(n,772,249,'800 123px Outfit',dark,-3,'center');
    const dx=75+810*t/12;
    rect(50,51,850,306,gradient(c.createLinearGradient(dx-130,0,dx+15,300),'#fff4d500','#fff4d534','#fff4d500'));
    scenery('ticketGrain',()=>{
      const rand=makeRandom(34);
      for(let i=0;i<41000;i++) rect(rand()*960,rand()*408,rand()*2,.75,'#62270428');
    });
  }

  function vinyl(t,name,n) {
    const cream='#fff1d8', black='#171323', orange='#fb5937';
    rect(0,0,960,408,'#ebaeb2');
    for(let j=0;j<4;j++) {
      const r=411-j*53;
      disc(855,223,r,['#df8396','#bf4266','#6d2e51',black][j]);
    }
    c.save(); c.translate(786,207);
    disc(0,0,293,'#4d203550');
    disc(0,0,285,'#110f19','#292430',4);
    const g=c.createConicGradient(.45+.14*sin(t*.6),0,0);
    for(let i=0;i<2;i++) {
      for(const [k,color] of [[0,'#16121c'],[.12,'#353346'],[.17,'#827e87'],[.22,'#353346'],[.36,'#14101c'],[.46,'#242433'],[.5,'#16121c']])
        g.addColorStop(k+i*.5,color);
    }
    disc(0,0,278,g);
    for(let i=112;i<278;i+=2.5) disc(0,0,i,null,'#09081794',i%32<3?2.6:.8);
    disc(0,0,101,orange,'#ffab78',2);
    disc(0,0,94,null,black,1);
    c.save(); c.rotate(.36*t-.8);
    for(let i=0;i<60;i++) {
      rect(81,-1,i%5===0?10:5,2,black);
      c.rotate(tau/60);
    }
    disc(0,-85,4,cream);
    c.restore();
    disc(0,0,8,black,'#ffb885',1.5);
    logo(-49,-45,98,black);
    type('B',0,56,'800 36px Outfit',black,0,'center');
    c.restore();
    logo(62,56,114,black);
    type('Intermission',59,179,'820 64px Outfit',black,-2.7);
    for(let i=0;i<56;i++) {
      const h=3+17*(.55+.45*sin(i*.55-t*2))*(.6+.4*cos(i*.11+t));
      rect(64+6.5*i,216-h,3.5,h*2,i<56*(1-t/12)?black:'#ae5b70');
    }
    type('UP NEXT IN  00:'+n,63,274,'500 16px Mono',black,1.8);
    title(name,62,325,35,399,black);
  }

  function fold(t,name,n) {
    const pine='#153d39', linen='#fff6dc';
    rect(0,0,960,408,'#e1eedc');
    const hues=['#b3d7bc','#85bca8','#50988e','#2a736e','#195453'];
    for(let j=0;j<5;j++){
      const x=573+42*j+9*sin(.32*t+j*.6);
      path([[x,0],[x-138,408],[960,408],[960,0]],null,1,true,
        gradient(c.createLinearGradient(x,0,x+92,30),hues[j],hues[j],hues[j+1]||pine));
    }
    c.save();
    c.translate(716,204+7*sin(t*.66)); c.rotate(-.07+.025*sin(t*.61));
    const tip=-150+12*sin(t*.66);
    const piece=(points,col)=>path(points,col,.45,true,col);
    c.save(); c.translate(4,26);
    piece([[-168,-35],[-61,0],[-104,tip],[54,-13],[125,-80],[190,-50],[134,-52],[45,61],[-98,124],[-61,49]],'#072f324a');
    c.restore();
    piece([[-84,37],[71,-140+9*cos(t*.66)],[32,42]],'#c6cfbc');
    piece([[71,-140+9*cos(t*.66)],[53,6],[15,33]],'#fbefd5');
    piece([[-173,-37],[43,11],[1,66]],linen);
    piece([[-173,-37],[-13,36],[25,64]],'#dca965');
    piece([[-58,39],[-104,tip],[61,6]],'#fffcea');
    piece([[-104,tip],[-58,39],[-30,19]],'#f5d098');
    piece([[-58,39],[52,0],[41,60],[-98,124]],'#f7d998');
    piece([[41,60],[125,-80],[6,14]],linen);
    piece([[41,60],[125,-80],[134,-52]],'#efb76e');
    piece([[125,-80],[190,-50],[134,-52]],'#fff8db');
    piece([[-58,39],[-12,31],[-98,124]],linen);
    c.restore();
    logo(64,59,114,pine);
    type('Intermission',60,179,'500 67px Outfit',pine,-2.5);
    for(let i=0;i<12;i++) {
      const x=65+29*i;
      path([[x,216],[x+10,206],[x+22,216]],null,1,true,i<12-t?'#287367':'#99bdac');
    }
    type('UP NEXT IN   00:'+n,63,262,'500 16px Mono',pine,1.7);
    title(name,62,316,37,385,pine);
  }

  function rounded(x,y,w,h,r,fill) {
    c.beginPath(); c.roundRect(x,y,w,h,r); c.fillStyle=fill; c.fill();
  }

  function splitflap(t,name,n) {
    const lemon='#ffcb44', dark='#0c0d10';
    rect(0,0,960,408,gradient(c.createLinearGradient(100,0,600,408),'#282a2c','#14151a',dark));
    logo(63,58,111,lemon);
    type('INTERMISSION',61,152,'500 19px Mono',lemon,4);
    title(name,59,218,46,381,white);
    for(let i=0;i<45;i++) rect(63+i*8,290,4,4,i<45*(1-t/12)?lemon:'#46474a');
    type('UP NEXT IN',63,337,'500 16px Mono',white,2);
    rounded(481,69,421,270,22,'#030406');
    rounded(481,64,421,270,22,'#37373b');
    rounded(483,66,417,266,21,'#08090c');
    const prev=String(min(12,+n+1)).padStart(2,'0'), p=ease((t%1)/.24);
    for(let i=0;i<2;i++) {
      c.save(); c.translate(591+i*200,199);
      function leaf(digit,top,scale=1) {
        if(scale<.001) return;
        c.save();
        c.scale(1,scale);
        c.beginPath(); c.rect(-100,top?-126:2,200,124); c.clip();
        rounded(-96,-123,192,246,12,gradient(c.createLinearGradient(0,-125,0,124),
          '#37373c','#24252a','#18191d'));
        type(digit,0,80,'690 224px Outfit',lemon,0,'center');
        rect(-96,top?-120:2,192,120,top?'#ffffff06':'#00000026');
        c.restore();
      }
      leaf(n[i],true);
      if(prev[i]!==n[i] && p<1) {
        leaf(prev[i],false);
        if(p<.5) leaf(prev[i],true,cos(p*PI));
        else leaf(n[i],false,-cos(p*PI));
      } else leaf(n[i],false);
      for(const x of [-91,91]) {
        rounded(x-4,-14,8,28,2,dark);
        rect(x-2,-10,4,20,'#59595e');
      }
      c.restore();
    }
  }

  function marquee(t,name,n) {
    const blue='#10152a', yellow='#ffdc7f', cream='#fff4cf', ruby='#9f222b';
    rect(0,0,960,408,blue);
    glow(480,170,580,420,'#872435');
    for(let j=0;j<3;j++) {
      rounded(47+j*5,80+j*5,866-j*10,284-j*10,20-j*4,[yellow,'#a3262d','#430e21'][j]);
    }
    rounded(83,116,794,212,5,gradient(c.createLinearGradient(0,116,0,328),'#e6a65c',cream,'#fff9df','#ffe7a1'));
    for(let i=0;i<5;i++) rect(83,133+i*43,794,1,'#a954262a');
    for(const s of [-1,1]) {
      for(let i=0;i<3;i++) {
        rect(480+(170+i*6)*s,49-i*8,s*(100-18*i),3,yellow);
      }
      spark(480+293*s,44,12,cream);
    }
    paintPanel('M309 106 L347 44 Q480 5 613 44 L651 106Z',ruby,yellow,3);
    logo(406,52,148,cream);
    function bulb(x,y,i) {
      const f=.5+.5*cos(i*.68-2.6*t);
      glow(x,y,19,19,'#ff9f20ba');
      disc(x,y,5.7,'#ffb248');
      c.globalAlpha=.34+.66*f;
      disc(x,y,5,cream); glow(x,y,10,10,'#ffeb9d');
      c.globalAlpha=1;
    }
    for(let i=0;i<=34;i++){
      const x=72+i*24;
      if(i<10 || i>24) bulb(x,101,i);
      bulb(x,343,34-i);
    }
    for(let i=1;i<10;i++){
      bulb(68,101+i*24,10-i);
      bulb(892,101+i*24,i);
    }
    type('INTERMISSION',483,196,'700 63px Oswald',blue,3,'center');
    type('UP NEXT IN   00:'+n,480,233,'500 17px Mono',ruby,2.2,'center');
    title(name,480,280,37,744,blue,'center');
  }

  function daybreak(t,name,n) {
    const blue='#212747', rose='#ad4156';
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,355),'#97c9dc','#ffe4c5','#feb09c','#f7876b'));
    glow(703,190,236,197,'#fff7c5');
    disc(703,198-t,78,'#fffcdd');
    for(const [x,y,r] of stars.slice(0,48)) glow(x+t*2,y*.57,r*143,3+r*5,'#fff8dd63');
    for(let j=0;j<5;j++) {
      const pts=[[0,408]];
      for(let x=0;x<=960;x+=3) {
        const u=x+t*(j+1)*.95;
        const y=218+j*38+26*sin(u*.011+j*4)+21*cos(u*.015-j)-37*field(u/75,j)+field(u/13,j)*8;
        pts.push([x,y]);
      }
      path([...pts,[960,408]],null,1,true,['#eb967d','#d16e71','#945373','#554569',blue][j]);
    }
    function balloon(x,y,s,color) {
      c.save(); c.translate(x,y); c.scale(s,s);
      for(const d of [-1,1]) path([[d*20,58],[d*8,88]],blue,1.6);
      rect(-10,82,20,13,blue);
      const envelope=paintPanel('M0 -65 C-66 -65 -85 -5 -46 37 L-15 72 H15 L46 37 C85 -5 66 -65 0 -65',color);
      c.clip(envelope);
      for(const d of [-1,1]) {
        c.save(); c.scale(d,1);
        paintPanel('M0 -65 Q-45 -40 -6 72 L-13 72 Q-82 -34 0 -65','#fff1c9');
        c.restore();
      }
      rect(-75,-65,150,145,gradient(c.createLinearGradient(-65,0,65,0),'#fca260ad','#fc916700','#4512319d'));
      rect(-25,64,50,8,blue);
      c.restore();
    }
    balloon(876-t*1.1,135+3*sin(t*.76),.42,'#47456e');
    balloon(575+t*1.1,126-1.6*t,.25,rose);
    balloon(692+t*2,105+5*sin(.6*t),.8,'#dc4c3b');
    rect(0,0,570,408,gradient(c.createLinearGradient(130,0,560,0),'#ffe6cc','#ffe6cce8','#ffe6cc00'));
    logo(64,55,114,blue);
    type('Intermission',60,179,'68px Georgia, serif',blue,-1.6);
    rect(65,211,340,1,'#b65e5e77');
    const dot=65+340*t/12;
    rect(65,210,dot-65,2,rose); disc(dot,211,5,rose);
    type('UP NEXT IN   00:'+n,64,259,'500 16px Mono','#8e3147',1.7);
    title(name,63,313,38,395,blue);
  }

  function popcorn(t,name,n) {
    const navy='#132244', tomato='#cf3732', butter='#ffd756', cream='#fff6cc';
    rect(0,0,960,408,butter);
    for(let j=0;j<24;j++) {
      const a=j*tau/24+.016*t;
      path([[709,178],[709+810*cos(a),178+810*sin(a)],[709+810*cos(a+.116),178+810*sin(a+.116)]],null,1,true,'#ffe887aa');
    }
    glow(200,198,540,460,butter);
    function kernel(x,y,s,a) {
      c.save(); c.translate(x,y); c.scale(s,s); c.rotate(a);
      paintPanel('M-12 7 C-25 4 -20 -13 -9 -11 C-9 -23 10 -21 10 -10 C25 -11 24 9 13 10 C13 22 -6 21 -5 12 Q-11 14 -12 7Z',cream,'#bd642c',1.6);
      paintPanel('M-16 6 Q-7 7 -6 -2 Q-1 6 6 1 Q0 14 12 10 Q3 24 -5 11Z','#f7bc44');
      disc(-3,4,3,'#c46c28'); c.restore();
    }
    glow(711,367,179,13,'#a94e34bd');
    c.save(); c.translate(711,237); c.rotate(.075+.018*sin(t*.52));
    const rand=makeRandom(876);
    for(let j=0;j<5;j++) for(let i=-3-j;i<=3+j;i++) {
      kernel(i*14,-157+j*15+rand()*13+Math.abs(i)*2,.78+rand()*.42,rand()*tau);
    }
    c.save();
    c.clip(paintPanel('M-126 -98 Q0 -81 126 -98 L92 120 Q0 133 -92 120Z',cream));
    for(let i=-4;i<=4;i++) {
      const x=i*36;
      path([[x-9,-103],[x+9,-103],[x*.72+7,131],[x*.72-7,131]],null,1,true,tomato);
    }
    rect(-127,-110,254,245,gradient(c.createLinearGradient(-120,0,120,0),'#a027163b','#ffffee00','#8e271638'));
    c.restore();
    paintPanel('M-130 -107 Q0 -90 130 -107 L129 -94 Q0 -74 -129 -94Z',tomato,cream,3);
    disc(0,7,72,navy,cream,6); disc(0,7,63,null,butter,2);
    logo(-47,-18,94,cream);
    for(let i=-1;i<=1;i++) spark(i*22,31,i?7:12,butter);
    c.restore();
    for(const [x,y,s] of [[525,124,.82],[886,72,.85],[904,240,.66],[547,352,1],[868,356,1.15]]) {
      kernel(x,y+(y>300?0:8*sin(x+t*1.1)),s,x+(y>300?0:t*.3));
    }
    logo(64,56,111,navy);
    type('Intermission',58,181,'870 70px Outfit',navy,-2.8);
    for(let i=0;i<12;i++) disc(69+i*30,216,6,i<12-t?tomato:null,tomato,1.4);
    type('UP NEXT IN   00:'+n,65,264,'500 16px Mono',navy,2);
    title(name,63,317,38,416,navy);
  }

  function prism(t,name,n) {
    rect(0,0,960,408,'#08081a');
    glow(753,157,458,326,'#452297');
    const x=690+59*sin(t*.4), y=193+60*cos(.41*t);
    // Each flute samples the same band of light at a different angle.
    for(let i=-10;i<=11;i++) {
      const a=i*31+692;
      c.save(); c.beginPath(); c.rect(a,0,31,408); c.clip();
      const h=y+(x-a)*(.75+.13*cos(.59*t))+44*sin(i*.41+t*.51);
      c.translate(a,h);
      c.transform(1,.86,0,1+.26*cos(i*.27+t*.41),0,0);
      rect(0,-740,31,1480,'#11092b');
      rect(0,-177,31,354,gradient(c.createLinearGradient(0,-177,0,177),
        '#11092b','#4c1eaf','#f24dac','#ffa776','#fffcec','#91fafa','#3175ed','#211187','#11092b'));
      c.restore();
      rect(a,0,31,408,gradient(c.createLinearGradient(a,0,a+31,0),'#ffffff33','#100b2100','#09052675'));
    }
    rect(0,0,960,408,gradient(c.createLinearGradient(275,0,660,0),'#08081a','#08081ade','#08081a00'));
    logo(64,57,112,white);
    type('INTERMISSION',65,145,'500 16px Mono','#bdb4ff',4);
    title(name,61,211,51,434,white);
    rect(65,285,349,1,'#65628b');
    rect(65,284,349*(1-t/12),3,gradient(c.createLinearGradient(65,0,414,0),'#95ecff','#efabff','#ffb68e'));
    type('UP NEXT IN   00:'+n,65,334,'500 16px Mono',white,2);
  }

  function tide(t,name,n) {
    const cream='#fff9df', mint='#91eddf';
    scenery('beach',()=>{
      const rand=makeRandom(73);
      rect(0,0,960,408,gradient(c.createLinearGradient(640,50,905,210),'#daa56e','#ffe3ac','#f8cd91'));
      for(let i=0;i<21000;i++) rect(450+510*rand(),rand()*408,rand()*1.6,1,'#ac694735');
      for(const [x,y] of [[837,104],[774,289]]) {
        c.save(); c.translate(x,y); c.rotate(.42);
        rect(-15,-13,30,80,'#fff6dc');
        for(let j=0;j<7;j++) rect(-15,6+j*9,30,4,'#55afb7');
        disc(9,9,42,'#864d3852');
        for(let i=0;i<12;i++) {
          c.rotate(tau/12);
          paintPanel('M0 0 L-11 -40 Q0 -46 11 -40Z',i%2?'#ff6742':cream);
          path([[0,0],[0,-43]],'#bd75464a',1);
        }
        disc(0,0,3,'#ba5538');
        c.restore();
      }
      for(let i=0;i<32;i++) {
        const x=923+21*sin(i*.39)+(i%2)*9;
        c.save(); c.translate(x,i*14-15);c.rotate(.57*cos(i*.39));
        rounded(-2,-4,4,8,2,'#985f3955'); c.restore();
      }
    });
    const edge=(y,i)=>700-.31*y+13*sin(y*.033+t*.76+i)+7*sin(y*.057-i*2+t*.69)+20*cos(.88*t-i)-i*54;
    for(let i=0;i<4;i++){
      const pts=[[0,0]];
      for(let y=0;y<=408;y+=2) pts.push([edge(y,i)+6*field(y*.18,i+t*.5),y]);
      const sea=gradient(c.createLinearGradient(321,0,670,105),'#034758','#088d96','#64d6c9');
      path([...pts,[0,408]],null,1,true,['#b573505c',sea,'#057e91a1','#075a76b3'][i]);
      if(!i) continue;
      const foam=i===1?'#f2ffebcc':'#b8fff950';
      path(pts.slice(1),foam,i===1?3:1.4);
      for(const [a,b,r,k] of stars.slice(0,i===1?1300:360)) {
        const y=b*1.14;
        const x=edge(y,i)+5-r*r*32+3*sin(t+a);
        disc(x,y,k*2,foam);
      }
    }
    rect(0,0,610,408,gradient(c.createLinearGradient(132,0,582,0),'#01354e','#003950cc','#00395000'));
    logo(64,54,115,cream);
    type('Intermission',59,174,'italic 69px Georgia, serif',cream,-1);
    const wave=[];
    for(let x=0;x<=340;x++) wave.push([64+x,211+3*sin(x*.121+t*1.8)]);
    path(wave,'#bcffef5e',1.5);
    path(wave.slice(0,1+floor(340*(1-t/12))),mint,2.4);
    type('UP NEXT IN   00:'+n,64,262,'500 16px Mono',mint,1.7);
    title(name,63,318,38,389,cream);
  }

  // Cinema collection
  function house(t,name,n) {
    const champagne='#f2c991',ivory='#fff6e2';
    rect(0,0,960,408,'#0c0910');
    glow(480,119,564,349,'#52362b');
    for(const s of [-1,1]) {
      c.save(); c.translate(480,0); c.scale(s,1);
      for(let i=0;i<4;i++) {
        const x=345+i*47;
        path([[x,-10],[x+34,-10],[x+28,274],[x,290]],null,1,true,'#100a12');
        const y=172-i*22;
        rect(x+8,y,5,27,champagne);
        glow(x+10,y+12,35,65,'#ff832db3');
        glow(x+10,y+12,9,37,'#ffcd85');
      }
      const w=295+15*sin(.55*t);
      path([[29,-10],[75,-10],[w+75,318],[w-145,318]],null,1,true,
        gradient(c.createLinearGradient(0,0,0,300),'#ffdda945','#ffbd7300'));
      c.restore();
    }
    glow(480,0,250,132,'#ffdb9c38');
    for(const [x,y,r,k] of stars.slice(0,340)) {
      c.globalAlpha=.24+.23*sin(t*.92+x);
      disc(x+6*sin(t*.44+k*9),y-t*(1+k),r*1.1,ivory);
    }
    c.globalAlpha=1;
    scenery('seats',()=>{
      for(let j=0;j<5;j++) {
        const w=41+j*12;
        for(let i=-14;i<15;i++){
          const a=(i+j%2*.5)*w;
          const y=298+j*(13+1.6*j)-.00022*a*a;
          c.save(); c.translate(480+a,y); c.rotate(-a*.00042);
          rounded(-w*.49,0,w*.98,w*1.1,w*.2,gradient(c.createLinearGradient(0,0,0,w*.72),
            '#c06c53','#7b2c2d','#431621','#200e17','#0e0810'));
          rounded(-w*.47,2,w*.94,w,w*.19,gradient(c.createLinearGradient(0,2,0,w*.64),
            '#882732','#46131d','#1d0913','#0b0710'));
          rect(-w*.48,0,w*.96,w,gradient(c.createLinearGradient(-w*.48,0,w*.48,0),'#08031275','#37021600','#13051066'));
          c.restore();
        }
      }
      rect(0,260,960,148,gradient(c.createLinearGradient(0,260,0,408),'#09061000','#080710ac'));
    });
    logo(425,42,110,ivory);
    type('INTERMISSION',482,110,'500 15px Mono',champagne,5,'center');
    title(name,480,172,51,662,ivory,'center');
    type('UP NEXT IN   00:'+n,480,247,'500 16px Mono',champagne,2,'center');
  }

  function aperture(t,name,n) {
    const gold='#efbc7c';
    rect(0,0,960,408,gradient(c.createLinearGradient(0,402,800,0),'#070c13','#11212c','#304957'));
    c.save(); c.translate(728,204);
    const metal=c.createConicGradient(-.31,0,0);
    for(let i=0;i<=8;i++) metal.addColorStop(i/8,['#10161c','#62737a','#202732','#090d13'][i%4]);
    disc(0,0,256,'#0b1015',metal,6);
    c.save(); c.rotate(.025*t);
    for(let i=0;i<180;i++) {
      const major=i%15===0, h=major?17:i%5===0?10:5;
      rect(-.7,-243,1.4,h,major?gold:'#64727d');
      if(major) type(String(i*2),0,-209,'500 11px Mono','#bec9cd',1,'center');
      c.rotate(tau/180);
    }
    c.restore();
    disc(0,0,199,metal,'#040910',5);
    for(let r=177;r<199;r+=3) disc(0,0,r,null,'#050912',1.6);
    disc(0,0,173,'#030711',metal,3);
    const radius=79+13*cos(.61*t);
    c.save(); c.beginPath(); c.arc(0,0,165,0,tau); c.clip();
    c.rotate(.06*t);
    for(let i=0;i<10;i++){
      const a=tau/10, x=radius*cos(a), y=radius*sin(a);
      path([[radius,0],[x,y],[x+(x-radius)*5,y*6],[radius+(radius-x)*5,5*y]],'#03070e',1,true,
        gradient(c.createLinearGradient(radius,0,radius,164),'#121f2b','#324856','#111a2a'));
      c.rotate(a);
    }
    c.restore();
    const u=17*sin(.56*t);
    glow(-72+u,-103,113,57,'#3bbdca98');
    glow(103-u,87,70,86,'#845df58a');
    glow(126,92,17,24,'#ff996d6e');
    path([[-14,-161],[2,-161]],'#fbc592',2);
    disc(0,0,62,'#0b1725','#567286',1);
    disc(0,0,58,'#050c16');
    type(n,0,20,'500 57px Mono',white,-1,'center');
    c.restore();
    logo(64,56,115,white);
    type('Intermission',60,175,'550 66px Outfit',white,-2);
    rect(64,207,347,1,'#bbc9dd55');
    rect(64,206,347*(1-t/12),2,gold);
    type('UP NEXT',64,257,'500 15px Mono',gold,3.4);
    title(name,62,314,39,379,white);
  }

  function cinemaGrain() {
    scenery('fineGrain',()=>{
      const rand=makeRandom(7245);
      for(let i=0;i<88000;i++) rect(rand()*960,rand()*408,1,.7,rand()<.5?'#11051112':'#fffada18');
    });
  }

  function atrium(t,name,n) {
    const ivory='#fff4d5', honey='#ffc98f';
    rect(0,0,960,408,'#5a2c2a');
    c.save();
    c.translate(729,300); c.scale(1+.002*t,1+.002*t); c.translate(-729,-300);
    const warm=['#8c4232','#be6743','#e79359','#f7b571'];
    for(let i=0;i<4;i++) {
      const x=440+56*i, y=209+9*i, r=254-51*i, h=405-30*i;
      rect(0,0,960,408,gradient(c.createLinearGradient(x,0,x+2*r,0),'#4a2324',warm[i],warm[i]));
      path([[x-20,h],[x+2*r,h-45],[960,408],[x-20,408]],null,1,true,'#5126299e');
      c.beginPath(); c.arc(x+r,y,r,PI,tau); c.lineTo(x+2*r,h-45); c.lineTo(x,h); c.closePath();
      c.lineWidth=3; c.strokeStyle='#ffcb8666'; c.stroke(); c.clip();
      rect(0,0,960,408,gradient(c.createLinearGradient(x,y,x+2*r,y),'#672524',warm[i],'#fbbd78'));
      c.translate(18,4);
      c.beginPath(); c.arc(x+r,y,r,PI,tau); c.lineTo(x+2*r,h-49); c.lineTo(x,h-14); c.closePath(); c.clip();
      c.translate(-18,-4);
    }
    rect(0,0,960,408,gradient(c.createLinearGradient(0,108,0,243),'#cb7771','#ffce86'));
    glow(729,209,97,94,'#ffdc8f');
    disc(729,205+5*sin(t*.38),27,ivory);
    rect(0,243,960,80,'#925353');
    for(const [x,y,r,k] of stars.slice(0,500))
      rect(728+(x-500)*.089*r+6*sin(t+k*7),243+y*.18,1+k*6,.8,'#ffdd916a');
    c.restore();
    rect(0,0,580,408,gradient(c.createLinearGradient(215,0,562,0),'#432022','#482224db','#42212700'));
    cinemaGrain();
    logo(64,57,117,ivory);
    type('Intermission',61,178,'67px Georgia, serif',ivory,-2);
    rect(65,211,334,1,'#dfad8470'); rect(65,210,334*(1-t/12),2,honey);
    type('UP NEXT IN   00:'+n,64,263,'500 16px Mono',honey,1.8);
    title(name,62,318,38,377,ivory);
  }

  function winterValley() {
    const rand=makeRandom(268);
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,340),'#263757','#617caa','#e2adb0'));
    glow(703,167,238,175,'#ffd2c69e');
    function fir(x,y,h,tone) {
      rect(x-h*.016,y-h*.8,h*.032,h*.8,tone);
      for(let j=0;j<11;j++) {
        const v=j/11,w=(.02+.15*v)*h, a=y-h+h*v*.83;
        path([[x,a],[x+w,a+h*.21],[x,a+h*.16],[x-w,a+h*.21]],null,1,true,tone);
      }
    }
    for(let i=0;i<4;i++) {
      const col=['#6a7592','#475c80','#344767','#1f3355'][i];
      for(let x=0;x<960;x+=2) {
        const y=136+49*i+21*cos(.015*x+i*4)+18*field(x/61,i);
        rect(x,y,2,408-y,col);
        fir(x,y+4,(8+i*10)*rand()+8,col);
      }
      glow(718,182+i*43,344,55,'#dedff557');
    }
    paintPanel('M0 350 Q475 270 960 316 V408 H0Z','#7895bd');
    paintPanel('M587 316 V264 L667 213 L741 264 V317Z','#15243d');
    path([[567,275],[667,205],[758,270]],'#e6e4ff',8);
    paintPanel('M667 205 H764 L850 267 H758Z','#a0b9d7');
    paintPanel('M742 267 H845 V318 H742Z','#233150');
    rect(779,202,15,40,'#1f2f4b'); rect(776,202,21,3,white);
    for(const [x,y] of [[656,240],[614,280],[684,280],[759,281],[798,281]]) {
      rect(x,y,23,24,'#ffc97a');
      rect(x+10,y,2,24,'#5c3335'); rect(x,y+9,23,2,'#5c3335');
      glow(x+12,y+13,51,45,'#ff914c80');
    }
    glow(694,326,123,14,'#ffe3b35b');
    paintPanel('M0 369 Q499 303 762 331 Q872 342 960 293 V408 H0Z','#405d83');
    for(const [x,h] of [[546,171],[578,106],[866,191],[923,249],[496,208],[820,82]])
      fir(x,333+h*.11,h,'#10203a');
    paintPanel('M0 362 Q477 327 695 371 Q838 398 960 326 V408 H0Z','#182b4a');
  }

  function bluehour(t,name,n) {
    scenery('winterValley',winterValley);
    for(let i=0;i<16;i++) {
      const v=(i+t*.94)%16;
      glow(786-v*2.6+4*sin(.39*v),199-5*v,8+v,9+v,'#e7e7ff23');
    }
    for(const [x,y,r,k] of stars.slice(0,630)) {
      c.globalAlpha=.23+.53*k;
      disc((x+17*sin(t*.5+k*32)+t*5)%1000-20,(y*1.23+t*(6+14*k))%440-14,.35+1.4*r,white);
    }
    c.globalAlpha=1;
    rect(0,0,633,408,gradient(c.createLinearGradient(151,0,600,0),'#101c35','#101d37eb','#131f3800'));
    logo(64,56,115,white);
    type('INTERMISSION',65,143,'500 16px Mono','#c2d8f7',4.4);
    title(name,61,211,48,402,white);
    rect(64,282,349,1,'#abcceb55'); rect(64,281,349*(1-t/12),2,'#ffcd90');
    type('UP NEXT IN   00:'+n,64,333,'500 16px Mono','#ffdbad',1.8);
  }

  function afterglow(t,name,n) {
    const pale='#fff2e4', blush='#ffbc9f';
    rect(0,0,960,408,'#100e19');
    c.save(); c.globalCompositeOperation='lighter';
    for(const side of [-1,1]){
      c.save(); c.translate(480,204); c.scale(side,side);
      const x=503+39*sin(t*.51+side), y=64+32*cos(t*.4+side);
      glow(x,y,400,335,'#95122c');
      glow(x,y,260,309,'#ab4012');
      glow(x-8,y,102,348,'#ffa241a8');
      glow(x-28,y,42,323,'#ff763575');
      glow(x-20,y,252,2,'#ff998666');
      for(const [a,b,r,k] of stars.slice(side===1?0:24,side===1?24:48)){
        const u=292+a*.2+13*sin(k*t*.61), v=b*1.36-245-t*1.8;
        const size=9+52*r+7*sin(t*.71+a);
        const light=c.createRadialGradient(u,v,0,u,v,size);
        light.addColorStop(0,'#ff996213'); light.addColorStop(.8,'#ffb68121'); light.addColorStop(1,'#ff927200');
        disc(u,v,size,light);
      }
      c.restore();
    }
    c.restore();
    glow(480,211,378,317,'#0e0a17db');
    c.save(); c.globalAlpha=.56; cinemaGrain(); c.restore();
    logo(424,55,112,pale);
    type('Intermission',480,187,'italic 79px Georgia, serif',pale,-2,'center');
    type('UP NEXT IN   00:'+n,480,248,'500 16px Mono',blush,2.3,'center');
    title(name,480,304,37,602,pale,'center');
  }

  function ribbons(t,name,n) {
    const gold='#f3d9a6',silk='#fff4da';
    rect(0,0,960,408,'#060f1c');
    glow(719,231,535,287,'#18354a');
    const z=t*.45;
    for(let j=0;j<3;j++){
      const x=683+130*sin(z+j);
      const thread=gradient(c.createLinearGradient(x-370,0,x+370,0),
        '#76625118','#ab743872','#f8c379b8','#fff2caef','#b28e58a3','#ffe6a1b6','#86543032');
      for(let i=0;i<57;i++){
        const f=i/56, a=f*PI, v=sin(a+z+j*2);
        c.beginPath(); c.moveTo(47,475+j*20+80*f);
        const mx=675+84*sin(z+j+f), my=222+136*cos(a+j+z*.7), dy=126*v;
        c.bezierCurveTo(340,320+v*46,mx-145,my+dy,mx,my);
        c.bezierCurveTo(mx+145,my-dy,922+109*cos(a-z),-80+240*j,1090,-125+296*j);
        c.strokeStyle=thread; c.lineWidth=i%8===0?1.05:.54; c.stroke();
      }
    }
    for(const [x,y,r,k] of stars.slice(0,180)){
      c.globalAlpha=.42+.3*cos(t*.8+x);
      disc(x+12*cos(t*.3+k*6),y+33-t*2,r*.94,gold);
    }
    c.globalAlpha=1;
    rect(0,0,600,408,gradient(c.createLinearGradient(210,0,600,0),'#060f1c','#060f1cdf','#060f1c00'));
    logo(64,57,116,gold);
    type('INTERMISSION',65,147,'500 16px Mono',gold,4.2);
    title(name,61,216,46,418,silk);
    const dx=64+(1-t/12)*335;
    rect(64,288,335,1,'#eac79555'); rect(64,288,dx-64,1,gold);
    spark(dx,288,6,silk);
    type('UP NEXT IN   00:'+n,64,337,'500 16px Mono',gold,1.8);
  }

  function laurel() {
    const rand=makeRandom(38);
    function stem(x,y,length,a,depth) {
      c.save(); c.translate(x,y); c.rotate(a);
      const brown='#352811';
      c.beginPath(); c.moveTo(0,0); c.quadraticCurveTo(length*.44,-length*.12,length,0);
      c.lineWidth=depth*1.2; c.strokeStyle=brown; c.stroke();
      if(depth>1) {
        stem(length,0,length*.71,rand()*.5-.2,depth-1);
        stem(length*.58,-length*.05,length*.74,.64+rand()*.45,depth-1);
        stem(length*.78,-length*.033,length*.52,-.57-rand()*.42,depth-1);
      } else {
        for(let j=0;j<5;j++) {
          c.save(); c.translate(j*length/5,0); c.rotate((j%2?1:-1)*(.26+rand()*.88));
          c.scale(.6+rand()*.6,.7+rand()*.7);
          paintPanel('M0 0 Q30 -19 63 -3 Q35 14 0 0',brown);
          c.restore();
        }
      }
      c.restore();
    }
    stem(990,-30,144,2.55,4);
    stem(968,430,108,-2.15,4);
    stem(-20,437,105,-.95,3);
    stem(-20,12,77,.53,3);
  }

  function hush(t,name,n) {
    const ink='#382e28', clay='#914830';
    rect(0,0,960,408,gradient(c.createLinearGradient(190,0,792,408),'#d4b898','#ffeecd','#fff3d9','#e4bf93'));
    const d=17*sin(t*.33);
    for(let j=-2;j<4;j++){
      const x=j*319+d;
      path([[x,0],[x+24,0],[x-201,408],[x-225,408]],null,1,true,'#b9784e20');
    }
    c.save();
    c.translate(480,204); c.rotate(.014*sin(t*.66)); c.scale(1.06+.009*cos(t*.52),1.07);
    c.translate(-480,-204);
    c.globalAlpha=.28; c.filter='blur(8px)';
    scenery('laurel',laurel); c.restore();
    cinemaGrain();
    logo(422,54,116,ink);
    type('Intermission',480,177,'italic 75px Georgia, serif',ink,-2,'center');
    rect(338,210,284,1,'#8454404d');
    disc(338+284*t/12,210,3.6,clay);
    type('UP NEXT IN   00:'+n,480,256,'500 16px Mono',clay,2.1,'center');
    title(name,480,311,38,563,ink,'center');
  }

  function northlight(t,name,n) {
    const ice='#c2fce9';
    rect(0,0,960,408,gradient(c.createLinearGradient(0,0,0,340),'#050d22','#113051','#398390'));
    for(const [x,y,r,k] of stars.slice(0,970)) {
      c.globalAlpha=.45+.32*sin(x+t*k);
      disc(x,y,.86*r,white);
    }
    c.globalAlpha=1;
    glow(680,253,345,202,'#75f5da85');
    c.save(); c.globalCompositeOperation='lighter';
    for(let j=0;j<2;j++) {
      c.save(); c.transform(1,0,-.19,1,0,0);
      for(let x=204;x<1090;x+=3) {
        const v=x*.013+t*.25+j*2.3;
        const y=127+j*59+44*cos(v)+18*sin(1.8*v+.27*t)-.19*(x-740);
        const h=95+88*field(x*.016,t*.14+j);
        c.globalAlpha=(.31+.54*field(x*.13,t*.14+j))*ease((x-310)/210);
        rect(x,y-h,3,h+37,gradient(c.createLinearGradient(0,y-h,0,y+37),
          '#1d695600','#674b9c48','#316e7d62',j?'#26ce79a6':'#21eaafa5','#0a602500'));
      }
      c.restore();
    }
    c.restore();
    scenery('glacier',()=>{
      const rand=makeRandom(2844);
      for(let j=0;j<3;j++){
        for(let x=0;x<960;x++) {
          const u=x+j*274;
          const v=72*field(.008*u,j)+23*field(.029*u,j)+7*field(.1*u,j)+2*rand();
          const y=275+j*28-v*(1-j*.23);
          rect(x,y,1,345-y,['#487290','#193856','#091936'][j]);
          if(j===0) rect(x,y,1,clamp((v-54)/33)*25*field(x*.12,2),'#bbdbeeab');
        }
      }
    });
    rect(0,320,960,88,gradient(c.createLinearGradient(0,320,0,408),'#21445b','#06172e'));
    for(const [x,y,r,k] of stars.slice(0,940)){
      c.globalAlpha=.6*exp(-(((x-691)/120)**2))*(.52+.48*sin(x+t*1.4));
      rect(x+5*cos(k*12+t),321+y*.24,1+28*r,.8,'#5eebcb');
    }
    c.globalAlpha=1;
    rect(0,0,650,408,gradient(c.createLinearGradient(162,0,605,0),'#061327','#061327db','#06132700'));
    logo(64,56,112,ice);
    type('Intermission',61,177,'66px Georgia, serif',white,-1.5);
    rect(65,210,344,1,'#99dac766'); rect(65,209,344*(1-t/12),2,ice);
    type('UP NEXT IN   00:'+n,64,261,'500 16px Mono',ice,1.8);
    title(name,62,317,38,412,white);
  }

  function timepiece(t,name,n) {
    const pale='#fff2ce',gold='#f7bf75';
    rect(0,0,960,408,'#110f12');
    glow(704,190,370,307,'#622d1f');
    glow(704,340,281,50,'#cf643945');
    glow(704,361,220,16,'#000000');
    c.save(); c.translate(706,204);
    const brass=gradient(c.createLinearGradient(-110,0,110,0),'#71351e','#ffd586','#934521','#61291d','#c57c3b','#ffdd90','#623120');
    for(const s of [-1,1]) {
      c.save(); c.scale(s,1);
      rect(98,-126,8,252,gradient(c.createLinearGradient(98,0,106,0),'#8d5533','#ffda99','#66362a'));
      for(const d of [-1,1]) {
        disc(102,118*d,7,brass);
        disc(102,133*d,11,brass);
      }
      c.restore();
    }
    const body='M-86 -126 C-86 -31 -6 -28 -6 0 C-6 28 -86 31 -86 126 H86 C86 31 6 28 6 0 C6 -28 86 -31 86 -126Z';
    const glass=paintPanel(body,
      gradient(c.createLinearGradient(-86,0,86,0),'#ffda9f88','#f6b78227','#3c121558','#ffe8c824','#fda75488'),'#ffd899be',1.7);
    c.save(); c.clip(glass);
    const p=t/12, pile=125-103*Math.sqrt(p), level=-103*(1-p)**.53;
    const sand=gradient(c.createLinearGradient(-70,0,65,0),'#f2a540','#ffdf84','#f28e38','#bc5222');
    rect(-86,level,172,-level,sand); rect(-86,level,172,2,pale);
    rect(-.9,0,1.8,pile,'#ffcd6f');
    path([[-94,pile+49],[-8,pile+2],[0,pile],[8,pile+2],[94,pile+49],[94,135],[-94,135]],null,1,true,sand);
    for(const [a,b,r,k] of stars.slice(0,600)){
      const x=a*.17-85, y=b*.7-126;
      if((y>=level && y<=0) || y>pile+Math.abs(x)*.54) disc(x,y,r*.98,k<.5?'#fff6a5b5':'#8d311389');
    }
    for(let i=0;i<40;i++) disc(2.4*sin(i*18),((t*3+i*.13)%1)*pile,.8,pale);
    c.restore();
    for(const s of [-1,1]){
      c.save(); c.scale(s,s);
      paintPanel('M-77 -115 Q-74 -58 -29 -35 Q-65 -65 -67 -115Z','#fff9ccaa');
      rounded(-122,-147,244,20,8,brass); rect(-115,-143,230,2,'#ffeeaa99');
      rect(-106,-128,212,5,brass);
      c.restore();
    }
    glow(0,0,58,48,'#ff963aa8');
    glow(0,0,49,2,'#ffe285');
    c.restore();
    logo(64,57,116,gold);
    type('Intermission',60,179,'italic 68px Georgia, serif',pale,-1.8);
    for(let i=0;i<12;i++) spark(69+i*29,212,5,i<12-t?gold:'#654333');
    type('UP NEXT IN   00:'+n,64,262,'500 16px Mono',gold,2.2);
    title(name,62,316,38,430,pale);
  }

  function cloudbank() {
    const rand=makeRandom(7727);
    for(let layer=0;layer<8;layer++){
      for(let i=0;i<63;i++){
        const x=450+rand()*510, y=189+layer*24+9*rand();
        const w=16+rand()*41;
        const h=(.18+rand()*.5)*w+layer*2;
        c.beginPath(); c.ellipse(x,y,w,h,0,0,tau);
        c.fillStyle=gradient(c.createLinearGradient(0,y-h,0,y+h),
          layer<4?'#ffdeb2':'#f9baa1',layer<4?'#efab96':'#c78a91','#776682','#564469');
        c.fill();
      }
    }
  }

  function windowseat(t,name,n) {
    const peach='#ffd8ae';
    rect(0,0,960,408,gradient(c.createLinearGradient(385,0,938,100),'#0f1528','#29283e','#655062'));
    glow(711,176,326,302,'#efa88773');
    rounded(509,-55,393,510,196,gradient(c.createLinearGradient(0,0,0,444),'#b48171','#382e3e','#1e1c30','#a37570'));
    rounded(520,-44,371,488,182,'#151a2e');
    rounded(527,-36,357,474,178,gradient(c.createLinearGradient(527,0,884,0),'#ffa76b','#53455b','#ecaa85'));
    c.save();
    rounded(541,-22,329,449,165,gradient(c.createLinearGradient(0,-10,0,247),'#364880','#9779a4','#ffab80','#ffdf9a'));
    c.clip();
    glow(697,162,180,161,'#ffdb84');
    rect(530,219,370,220,gradient(c.createLinearGradient(0,219,0,388),'#f3b696','#524365'));
    disc(697,129+4*sin(.4*t),26,'#fffad9');
    c.save(); c.translate(-t*5,0); scenery('cloudbank',cloudbank); c.restore();
    glow(707,194,166,45,'#ffda7594');
    c.translate(0,1.4*sin(.87*t));
    paintPanel('M488 262 L790 189 L819 143 L808 205 L505 350Z',
      gradient(c.createLinearGradient(650,206,689,293),'#fff2c6','#e8b8ae','#614e70','#17203b'));
    path([[513,295],[791,194],[819,143]],'#fff4c8',1.6);
    paintPanel('M790 189 L819 143 L808 205Z','#6a4264');
    path([[617,232],[662,275],[650,282]],'#936c83',1);
    path([[522,329],[805,201]],'#291931',3);
    path([[685,253],[697,267],[724,249],[715,240]],null,1,true,'#463d59');
    glow(813,166,36,31,'#ffb57680');
    c.restore();
    logo(64,56,116,white);
    type('INTERMISSION',65,141,'500 16px Mono',peach,4.2);
    title(name,61,209,45,393,white);
    rect(65,282,333,1,'#f3c5af59');
    rect(65,281,333*(1-t/12),2,peach);
    type('UP NEXT IN   00:'+n,64,331,'500 16px Mono',peach,2);
  }

  const styles = new Map(Object.entries({ slipstream, orbit, leader, spellbound, firefly, dragonfire, jumpgate, neon, helix, silhouette, brass, dossier, vespers, cutaway, threshold, halftone, nightwatch, ascendant, secondwind, ronin, skyrail, saddle, outlaw, paintedsky, landfall, blacksail, sunvault, nightrun, apex, fastback, velvet, admitone, vinyl, fold, splitflap, marquee, daybreak, popcorn, prism, tide, house, aperture, atrium, bluehour, afterglow, ribbons, hush, northlight, timepiece, windowseat }));
  return (canvas, style, time, next) => {
    const scene = styles.get(style);
    if (typeof scene !== 'function') throw new Error(`there is no intermission called ${style}`);
    c = canvas.getContext('2d');
    c.save();
    c.scale(canvas.width/960, canvas.height/408);
    const t = clamp(time/12)*12;
    scene(t, next.trim().replace(/\s+/g, ' ') || 'Coming up next',
      String(max(1, Math.ceil(12-t))).padStart(2, '0'));
    rect(0, 0, 960, 408, 'rgba(0,0,0,' + (1-ease(t/.5)*ease((12-t)/.65)) + ')');
    c.restore();
  };
}

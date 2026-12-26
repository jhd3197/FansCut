// The editor and batch exporter share a 600 × 900 design grid, drawn at 2×.
export const covers = {
  ribbon: { label: 'Ribbon', slots: 2, color: '#a32630' },
  velocity: { label: 'Velocity', slots: 3, color: '#ffac23' },
  vault: { label: 'Steelbook', slots: 3, color: '#e0b977' },
  double: { label: 'Double bill', slots: 2, color: '#195495' },
  archive: { label: 'Box set', slots: 9, color: '#d9b677' },
  premiere: { label: 'Premiere', slots: 3, color: '#ffc85d' },
  midnight: { label: 'Midnight', slots: 1, color: '#f2d08c' },
};

export function defaultCover(count) {
  return count === 1 ? 'premiere' : count === 2 ? 'ribbon' : count === 3 ? 'velocity' : 'archive';
}

export function collectionInfo(films) {
  const years = films.map(f => Number(f.year)).filter(y => y >= 1000 && y <= 9999);
  const first = Math.min(...years), last = Math.max(...years);
  return {
    span: !years.length ? '' : first === last ? String(first) : first + ' – ' + last,
    count: films.length === 1 ? 'FEATURE FILM' : films.length + '-MOVIE COLLECTION',
  };
}

const ROMAN = [[50, 'L'], [40, 'XL'], [10, 'X'], [9, 'IX'], [5, 'V'], [4, 'IV'], [1, 'I']];
export function roman(n) {
  let out = '';
  for (const [value, letters] of ROMAN) for (; n >= value; n -= value) out += letters;
  return out;
}

// The two lines under the title of films that play as one.
export function marathonLines(count) {
  return { count: 'THE MARATHON CUT', span: 'FILMS  I – ' + roman(count) };
}

export function posterName(name) {
  return (name.replace(/[\\/:*?"<>|]/g, '-').trim().slice(0, 110) || 'Collection') + ' - poster.jpg';
}

// Fit one or two lines, including unbroken words. Use the same scale for both.
export function fitLines(measure, text, width) {
  const words = text.trim().split(/\s+/);
  let lines = [words.join(' ')], widest = measure(lines[0]);
  if (widest > width * 1.12) {
    for (let i = 1; i < words.length; i++) {
      const pair = [words.slice(0, i).join(' '), words.slice(i).join(' ')];
      const w = Math.max(...pair.map(measure));
      if (w < widest) { widest = w; lines = pair; }
    }
  }
  return { lines, scale: Math.min(1, width / widest) };
}

export function drawCollectionPoster(canvas, { style, name, count, span, panels, color, logo }) {
  const c = canvas.getContext('2d');
  c.save();
  c.scale(canvas.width / 600, canvas.height / 900);
  c.imageSmoothingQuality = 'high';
  const paper = '#fff6de', ink = '#0b1016';
  function ramp(x, y, u, v, ...colors) {
    const g = c.createLinearGradient(x, y, u, v);
    colors.forEach((col, i) => g.addColorStop(i / (colors.length - 1), col));
    return g;
  }
  function box(x, y, w, h, fill) {
    c.fillStyle = fill;
    c.fillRect(x, y, w, h);
  }
  function edge(x, y, w, h, stroke, line = 1) {
    c.strokeStyle = stroke;
    c.lineWidth = line;
    c.strokeRect(x, y, w, h);
  }
  function label(text, x, y, font, fill, spacing = 0, width = 545) {
    c.font = font;
    c.letterSpacing = spacing + 'px';
    c.textAlign = 'center';
    c.textBaseline = 'middle';
    c.fillStyle = fill;
    c.fillText(text, x + spacing / 2, y, width);
  }
  function headline(text, y, w, h, size, fill, font = '700 SIZEpx Oswald', spacing = 0) {
    const face = s => font.replace('SIZE', s);
    c.font = face(size);
    c.letterSpacing = spacing + 'px';
    const { lines, scale } = fitLines(s => c.measureText(s).width, text, w);
    const s = Math.min(size * scale, h / lines.length);
    lines.forEach((line, i) => {
      label(line, 300, y + s * (i - (lines.length - 1) / 2), face(s), fill, spacing, w);
    });
  }
  function brand(y, w = 88) {
    if (logo) c.drawImage(logo, 300-w/2, y-w*.1225, w, w*.245);
  }
  function art(panel, x, y, w, h) {
    const { image, focus = .4 } = panel;
    if (!image) {
      box(x, y, w, h, ramp(x,y,x+w,y+h,ink,color));
      label(panel.title, x+w/2, y+h/2, '650 25px Outfit', paper, 0, w*.87);
      return;
    }
    const scale = Math.max(w / image.width, h / image.height);
    const sw = w / scale, sh = h / scale;
    c.drawImage(image, (image.width-sw)*focus, (image.height-sh)*focus, sw, sh, x, y, w, h);
  }
  const title = name.toUpperCase();
  const foil = ramp(0,0,600,175,color,paper,color,paper,color);
  const light = '#ffffff';
  // the designs with room for one line get both, unless the second is only the years
  const line = /[a-z]/i.test(span) ? count + '   /   ' + span : count;
  box(0,0,600,900,ink);

  if (style === 'ribbon') {
    // A printed sash with a soft downward bow.
    panels.forEach((p,i) => art(p,0,i*450,600,450));
    box(0,0,600,900,ramp(0,0,0,900,'#000b','#0000','#0005','#0000','#000c'));
    brand(39,100);
    if (span) label(span,300,861,'500 18px "DM Mono"',light,4);
    c.save();
    c.shadowColor = '#000a'; c.shadowBlur = 30; c.shadowOffsetY = 10;
    const sash = new Path2D('M-2 353 Q300 399 602 353 V518 Q300 567 -2 518Z');
    c.fillStyle = ramp(0,350,600,500,color,'#181010',color);
    c.fill(sash);
    c.restore();
    c.strokeStyle = foil;
    for (const [start, depth, weight] of [[354,46,5],[365,46,1],[506,49,1],[517,49,5]]) {
      c.lineWidth = weight;
      c.beginPath(); c.moveTo(0,start); c.quadraticCurveTo(300,start+depth,600,start); c.stroke();
    }
    for (const side of [1,-1]) {
      c.save();
      if (side < 0) { c.translate(600,0); c.scale(-1,1); }
      for (let i=0; i<6; i++) box(0,412+i*9,31-i*4,1.5,paper);
      c.restore();
    }
    headline(title,434,503,86,69,paper,'800 SIZEpx Outfit',1);
    label(count,300,501,'650 19px Outfit',paper,4,500);
  } else if (style === 'velocity') {
    // Slanted, overlapping cuts with a single shared vanishing direction.
    const h = 660 / panels.length;
    panels.forEach((p,i) => {
      const y=i*h;
      c.save();
      c.beginPath();
      c.moveTo(0,y); c.lineTo(600,y-86); c.lineTo(600,y+h-86); c.lineTo(0,y+h);
      c.closePath(); c.clip();
      if (i) art(p,0,y-86,600,h+86); else art(p,0,0,600,h);
      box(0,y-86,600,h+86,ramp(0,0,235,0,'#020813b0','#02081300'));
      if (p.year) label(String(p.year),65,y+h-44,'500 19px "DM Mono"',light,2,90);
      c.restore();
      c.save(); c.transform(1,-86/600,0,1,0,y+h);
      box(0,-8,600,10,ink); box(0,-7,600,4,color); c.restore();
    });
    c.save();
    c.transform(1,-86/600,-.1,1,67,59);
    headline(title,680,526,132,90,light,'700 SIZEpx Oswald',1);
    c.restore();
    box(37,800,526,2,color);
    label(line,300,837,'750 ' + (line === count ? 25 : 21) + 'px Outfit',color,line === count ? 3 : 2);
    brand(877,74);
  } else if (style === 'vault') {
    // Narrow vertical portraits under a metallic slipcase.
    const w=540/panels.length;
    panels.forEach((p,i) => {
      art(p,30+w*i,40,w,610);
      if (i) box(28+i*w,40,4,580,ink);
    });
    box(0,35,600,630,ramp(0,35,0,479,ink,'#0b101600','#0b101600','#0b101660',ink));
    brand(74);
    edge(16,16,568,868,foil,2); edge(22,22,556,856,color,.8);
    headline(title,630,492,156,68,foil,'bold SIZEpx Georgia, serif',1.5);
    box(144,735,312,1,foil);
    c.save(); c.translate(300,735); c.rotate(Math.PI/4); box(-6,-6,12,12,color); c.restore();
    label(count,300,782,'600 19px Outfit',paper,3.5,480);
    label(span,300,829,'500 16px "DM Mono"',color,4);
  } else if (style === 'double') {
    // Keep the original key art and lettering intact.
    box(0,0,600,900,paper);
    box(0,0,600,73,color); box(0,0,600,73,'#0003');
    brand(37,116);
    if (!logo) label(count,300,37,'700 19px Outfit',light,4);
    headline(title,168,545,144,84,ink,'700 SIZEpx Oswald');
    const w=Math.min(268,534/panels.length);
    panels.forEach((p,i) => {
      const x=300+(i-panels.length/2)*(w+12)+6;
      art(p,x,270,w,w*1.5); edge(x,270,w,w*1.5,ink,2);
      label(p.year || '',x+w/2,707,'500 21px "DM Mono"',ink,4);
    });
    box(0,747,600,153,color); box(0,747,600,153,'#0003');
    for (let i=0; i<20; i++) {
      box(7+i*30,758,16,10,paper); box(7+i*30,880,16,10,paper);
    }
    label(logo ? line : 'COLLECTOR’S EDITION',300,823,'700 35px Oswald',light,2,542);
  } else if (style === 'premiere') {
    // An illustrated lead with circular cameos from the sequels.
    art(panels[0],0,0,600,634);
    box(0,0,600,635,ramp(0,0,0,632,'#0006','#0000','#0000','#0000','#0b101677',ink));
    box(0,0,600,60,foil);
    label(count,300,31,'800 23px Outfit',ink,4,525);
    panels.slice(1).forEach((p,i) => {
      const x = 300+(i-(panels.length-2)/2)*161;
      c.save();
      c.beginPath(); c.arc(x,526,74,0,Math.PI*2);
      c.fillStyle=ink; c.fill();
      c.strokeStyle=foil; c.lineWidth=5; c.stroke();
      c.beginPath(); c.arc(x,526,68,0,Math.PI*2); c.clip();
      art(p,x-68,458,136,136);
      c.restore();
    });
    headline(title,711,530,142,75,foil,'850 SIZEpx Outfit',-1);
    label(span,300,813,'500 17px "DM Mono"',paper,4);
    brand(865);
  } else if (style === 'midnight') {
    // One picture under a gilded arch, on a night sky.
    const ivory='#fff4d7';
    const deep='#'+[1,3,5].map(i => Math.round(parseInt(color.slice(i,i+2),16)*.7).toString(16).padStart(2,'0')).join('');
    const gilt=ramp(55,0,542,0,deep,color,'#fffbe7',color,deep);
    const star=(x,y,r,fill) => {
      c.fillStyle=fill; c.beginPath(); c.moveTo(x,y-r*1.45);
      for (let i=0; i<4; i++) {
        const a=Math.PI*i/2, cos=Math.cos(a), sin=Math.sin(a);
        c.quadraticCurveTo(x+.14*r*(cos+sin),y+.14*r*1.45*(sin-cos),x+r*cos,y+r*1.45*sin);
      }
      c.fill();
    };
    const stroke=(d,w) => { c.strokeStyle=gilt; c.lineWidth=w; c.stroke(new Path2D(d)); };
    box(0,0,600,900,ramp(0,0,0,900,'#05111e','#071c2d','#040e18'));
    const arch='M52 589V314A248 248 0 0 1 548 314V589';
    c.save();
    c.clip(new Path2D(arch+'Z'));
    art(panels[0],52,62,496,555);
    box(0,60,600,530,ramp(0,60,0,589,'#02162966','#071c2d00','#071c2d00','#071c2d6a','#071c2d'));
    c.restore();
    stroke(arch,2); stroke('M44 580V314A256 256 0 0 1 556 314V580',.65);
    stroke('M17 17H583V883H17Z',1.4); stroke('M23 23H577V877H23Z',.5);
    let seed=12;
    const random=() => (seed=seed*16807%2147483647)/2147483647;
    for (let i=0; i<550; i++) {
      const x=30+random()*540, y=27+random()*840;
      if (y<555 && Math.hypot(x-300,Math.min(0,y-314))<265) continue;
      c.globalAlpha=.15+random()*.67;
      star(x,y,.25+random()*1.3,color);
    }
    c.globalAlpha=1;
    for (const side of [1,-1]) {
      c.save();
      if (side < 0) { c.translate(600,0); c.scale(-1,1); }
      stroke('M23 137Q23 23 137 23M23 106Q35 34 106 23M23 817Q28 876 87 877M23 794Q23 877 106 877',.9);
      for (const [x,y,r] of [[82,92,10],[57,145,4],[143,56,4],[37,215,3],[52,578,6],[73,819,4]]) star(x,y,r,gilt);
      c.restore();
    }
    star(300,62,16,ivory); star(273,62,4,ivory); star(327,62,4,ivory);
    stroke('M110 549H276M324 549H490',.9); star(300,549,7,ivory);
    label(count,300,523,'600 16px Outfit',ivory,4,430);
    headline(title,651,518,172,94,gilt,'bold SIZEpx Georgia, serif',2);
    if (span) {
      label(span,300,764,'500 20px Outfit',ivory,4,300);
      stroke('M73 762H142M458 762H527',1);
    }
    brand(822,120);
  } else {
    box(0,0,600,900,ramp(0,0,600,900,'#1d232b',ink,'#15171c'));
    edge(17,17,566,866,foil,2); edge(23,23,554,854,color,.7);
    brand(60);
    headline(title,140,492,100,57,foil,'bold SIZEpx Georgia, serif',1);
    const cols=panels.length<=4 ? 2 : 3;
    const rows=Math.ceil(panels.length/cols);
    const w=Math.min((514-8*(cols-1))/cols,(568-8*(rows-1))/rows/1.5);
    const cells = [...panels];
    if (cells.length === 8) cells.splice(4,0,null);
    cells.forEach((p,i) => {
      const row=Math.floor(i/cols), items=Math.min(cols,cells.length-row*cols);
      const x=300+(i%cols-items/2)*(w+8)+4;
      const y=483+(row-rows/2)*(w*1.5+8)+4;
      if (!p) {
        edge(x+5,y+5,w-10,w*1.5-10,foil);
        label('VIII',300,478,'44px Georgia, serif',foil,0);
        label('FILMS',300,513,'600 11px Outfit',paper,4);
        return;
      }
      art(p,x,y,w,w*1.5); edge(x,y,w,w*1.5,color,.9);
    });
    label(count,300,805,'700 22px Outfit',paper,3.2,492);
    label(span,300,846,'500 15px "DM Mono"',color,4);
  }
  c.restore();
}

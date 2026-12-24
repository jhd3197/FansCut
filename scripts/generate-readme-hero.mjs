/**
 * node scripts/generate-readme-hero.mjs           Render the loop and reduced-motion still
 * node scripts/generate-readme-hero.mjs 0 2.8 9  Preview individual times in work/fc-hero/
 *
 * The GIF and still go in docs/screenshots/. The MP4 and WebP stay in work/fc-hero/.
 * Adapted from Juan Denis's ServerKit README renderer. Uses the UI's Playwright
 * install, Chromium with WebGL 2 and FFmpeg with libx264 and libwebp_anim.
 * Set CHROME_PATH to select a Chromium executable.
 */
import { spawn, execFileSync } from 'node:child_process';
import { once } from 'node:events';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const { chromium } = createRequire(join(root, 'ui/package.json'))('@playwright/test');
const work = join(root, 'work/fc-hero');
const banner = join(root, 'docs/screenshots/fanscut-hero');
const movie = join(work, 'FansCut.mp4');
const duration = 12, fps = 30;
const previews = process.argv.slice(2).map(Number);
if (previews.some(t => !(t >= 0 && t < duration))) throw Error('Preview times must be in [0, 12).');
const font = name => 'url(data:font/woff2;base64,' +
    readFileSync(join(root, 'ui/src/fonts/' + name + '.woff2')).toString('base64') + ')';
mkdirSync(work, { recursive: true });
const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH,
    channel: !process.env.CHROME_PATH && !existsSync(chromium.executablePath()) ? 'chrome' : undefined,
    args: ['--enable-unsafe-swiftshader'],
});
try {
    const page = await browser.newPage();
    await page.evaluate(setup, {
        duration, fps,
        bold: font('Outfit'), medium: font('DMSans'), mono: font('DMMono-500'),
        logo: readFileSync(join(root, 'ui/src/brand/logo-white.svg'), 'utf8'),
    });
    const render = async t => Buffer.from((await page.evaluate(s => window.frame(s), t)).split(',')[1], 'base64');
    if (previews.length) {
        for (const t of previews) writeFileSync(join(work, 'at-' + t + '.png'), await render(t));
    } else {
        const enc = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'image2pipe', '-framerate', String(fps),
            '-i', '-', '-c:v', 'libx264', '-crf', '15', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', movie],
        { stdio: ['pipe', 'ignore', 'inherit'] });
        const finished = once(enc, 'close');
        try {
            for (let i = 0; i < duration * fps; i++) {
                const frame = await render(i / fps);
                if (!i) {
                    execFileSync('ffmpeg', ['-v', 'error', '-y', '-i', '-', '-filter_complex',
                        'scale=1280:672:flags=lanczos,split[a][b];[a]palettegen=reserve_transparent=0[p];' +
                        '[b][p]paletteuse=dither=none', '-compression_level', '9', banner + '.png'],
                    { input: frame });
                }
                if (!enc.stdin.write(frame)) await once(enc.stdin, 'drain');
                if (i % fps === 0) console.log('Rendered second', i / fps);
            }
        } finally {
            enc.stdin.end();
        }
        if ((await finished)[0]) throw Error('MP4 encoding failed');
        const input = ['-v', 'error', '-y', '-i', movie];
        execFileSync('ffmpeg', [...input, '-vf', 'scale=800:420:flags=lanczos',
            '-r', '30', '-c:v', 'libwebp_anim', '-quality', '75', '-compression_level', '4',
            '-loop', '0', join(work, 'FansCut.webp')]);
        execFileSync('ffmpeg', [...input, '-filter_complex',
            'select=not(mod(n\\,2)),scale=640:336:flags=area,split[a][b];' +
            '[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=none',
            '-r', '15', '-loop', '0', banner + '.gif']);
    }
} finally {
    await browser.close();
}

// World units are half-resolution pixels. Every shot is a function of the same
// clock, so individual frames and motion-blur samples can be rendered out of order.
async function setup({ duration, fps, bold, medium, mono, logo }) {
    document.fonts.add(await new FontFace('Display', bold, { weight: '100 900' }).load());
    document.fonts.add(await new FontFace('Medium', medium, { weight: '100 1000' }).load());
    document.fonts.add(await new FontFace('Mono', mono).load());
    const { sin, cos, PI, min, max, abs, exp, pow } = Math;
    const W = 960, H = 504, cx = W / 2, cy = H / 2;
    const tau = PI * 2;
    const mix = (a, b, p) => a + (b - a) * p;
    const ramp = (a, b, t) => min(1, max(0, (t - a) / (b - a)));
    const ease = (a, b, t) => {
        const p = ramp(a, b, t);
        return p * p * (3 - 2 * p);
    };
    const out = p => 1 - (1 - p) ** 4;
    let seed = 127;
    const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
    const particles = Array.from({ length: 200 }, () => [random(), random(), random(), random()]);
    const white = '#f5fafc', blue = '#34c9ff', night = '#041019';
    const brand = new Image();
    brand.src = 'data:image/svg+xml,' + encodeURIComponent(logo);
    await brand.decode();
    function canvas(w = W, h = H, scale = 2) {
        const el = document.createElement('canvas');
        el.width = w * scale;
        el.height = h * scale;
        const c = el.getContext('2d');
        c.scale(scale, scale);
        return c;
    }
    const g = canvas(), film = canvas();
    function grad(paint, ...colors) {
        colors.forEach((color, i) => paint.addColorStop(i / (colors.length - 1), color));
        return paint;
    }
    function box(c, x, y, w, h, r, fill) {
        c.beginPath();
        c.roundRect(x, y, w, h, r);
        c.fillStyle = fill;
        c.fill();
    }
    function glow(c, x, y, r, rgb) {
        c.fillStyle = grad(c.createRadialGradient(x, y, 0, x, y, r), rgb, rgb.slice(0, 7) + '00');
        c.fillRect(x - r, y - r, r * 2, r * 2);
    }
    function text(c, str, x, y, size, color = white, tracking = -size * .032, face = 'Display') {
        const weight = face === 'Display' ? 770 : face === 'Medium' ? 550 : 400;
        c.font = weight + ' ' + size + 'px ' + face;
        c.letterSpacing = tracking + 'px';
        c.textAlign = 'center';
        c.fillStyle = color;
        c.fillText(str, x, y);
    }
    function lamp(c, x, y, r, color, power) {
        box(c, x - r, y - r, r * 2, r * 2, r, color);
        c.save();
        c.globalCompositeOperation = 'lighter';
        c.globalAlpha *= power;
        glow(c, x, y, r * 6, color + '48');
        glow(c, x, y, r * 2.5, color + 'aa');
        c.restore();
    }

    // Separate the mark from the lettering in the original 2052 x 503 logo.
    function mark(c, x, y, size, tile) {
        c.save();
        c.globalAlpha *= tile;
        box(c, x, y, size, size, .214 * size, grad(c.createLinearGradient(x, y, x + size, y + size),
            '#51d9ff', '#00aeef', '#0085cb'));
        c.lineWidth = size * .008;
        c.strokeStyle = '#d6f7ff80';
        c.stroke();
        c.restore();
        c.drawImage(brand, 31, 31, 548, 441, x + .172 * size, y + .236 * size, .656 * size, .528 * size);
    }

    // Two strips curl past the title. Advance an exact number of perforations
    // per cycle so the sprockets and the lights match across the loop boundary.
    function ribbons(phase) {
        for (const side of [-1, 1]) {
            g.save();
            if (side < 0) {
                g.translate(W, H);
                g.rotate(PI);
            }
            const path = (x, h) => 23 - .28 * x + 57 * sin(.006 * x + phase + .9)
                + h * (1 + .33 * cos(.009 * x + phase));
            const band = (x, end, a, b, color) => {
                g.beginPath();
                for (let u = x; u < end; u += 8) g.lineTo(u, path(u, a));
                g.lineTo(end, path(end, a));
                for (let u = end; u > x; u -= 8) g.lineTo(u, path(u, b));
                g.lineTo(x, path(x, b));
                g.fillStyle = color;
                g.fill();
            };
            band(-10, W, -55, 55, '#0b293d');
            for (let j = -2; j < 7; j++) {
                const x = 144 * (j + (phase / tau * 3) % 1);
                band(x, x + 140, -34, 34, '#041321');
                for (let i = 0; i < 6; i++) {
                    for (const s of [-1, 1]) band(x + i * 24, x + i * 24 + 14, s * 39, s * 48, '#2b7497');
                }
            }
            for (let i = 0; i < 9; i++) {
                const h = 56 + 3 * i + i * i * .55;
                band(-10, W, h, h + 1.25, i === 0 ? '#48c2f9' : '#249bee52');
                const x = W * ((phase / tau * 2 + i * .618 + .113) % 1);
                lamp(g, x, path(x, h), i ? 1.7 : 3.5, '#59cfff', 1);
                if (!i) glow(g, x, path(x, h), 80, '#00aeef80');
            }
            g.restore();
        }
    }
    function title(t) {
        const phase = t * tau / duration;
        if (t < 2) t += duration;
        const slide = ease(9.89, 10.72, t);
        const size = mix(360, 128, slide);
        const x = mix(cx - 180, 141, slide), y = mix(cy - 180, 151, slide);
        const dive = ramp(duration + .78, duration + 1.43, t);
        const zoom = exp(3.25 * dive ** 3);
        const ax = x + size * .475, ay = y + size * .513;
        g.save();
        g.translate(mix(ax, cx, ease(.02, .79, dive)), mix(ay, cy, ease(.02, .79, dive)));
        g.rotate(-.2 * dive ** 2);
        g.scale(zoom, zoom);
        g.translate(-ax, -ay);
        g.globalAlpha = ease(9.48, 9.85, t);
        g.fillStyle = night;
        g.fillRect(0, 0, W, H);
        g.globalAlpha *= ease(9.85, 10.65, t);
        glow(g, 100, 90, 480, '#005da946');
        glow(g, 840, 450, 440, '#007fbc36');
        ribbons(phase);
        g.fillStyle = grad(g.createRadialGradient(cx, cy, 120, cx, cy, 512), night, '#041019ef', '#04101900');
        g.fillRect(0, 0, W, H);
        for (const [u, v, f, r] of particles) {
            const px = u * W + 26 * cos(phase + f * tau), py = v * H - 44 * sin(phase + r * tau);
            if (abs(px - cx) > 348 || abs(py - cy) > 173) {
                g.fillStyle = '#84dcff64';
                g.fillRect(px, py, r * 2, r * 2);
            }
        }
        const reveal = out(ramp(10.18, 10.96, t));
        g.save();
        g.beginPath();
        g.rect(x + size + 6, 110, 610, 200);
        g.clip();
        g.globalAlpha *= reveal;
        g.drawImage(brand, 600, 0, 1452, 503, 291 - 133 * (1 - reveal), 121, 540, 187);
        g.restore();
        const tag = out(ramp(10.43, 11.18, t));
        g.globalAlpha *= tag;
        text(g, 'Filler-free copies for your Plex library.', cx, 356 + 42 * (1 - tag), 40, '#dceef7', -1.25, 'Medium');
        text(g, 'YOUR ORIGINALS STAY UNTOUCHED', cx, 108 - 31 * (1 - tag), 18, '#83dfff', 3.1, 'Mono');
        g.globalAlpha = ease(9.48, 9.85, t);
        glow(g, x + size / 2, y + size / 2, size * 1.22, '#00aeef54');
        mark(g, x, y, size, ease(9.67, 10.07, t));
        g.restore();
    }

    const shots = [
        { name: 'Plex shows', action: 'Skip filler', time: 2.08, color: '#72e4ff', shade: '#00aeef',
            icon: 'M3 8H21V21H3ZM6 4H18M9 1H15M10 12L15 14.5L10 17Z' },
        { name: 'Intros', action: 'Trim intros', time: 4.4, color: '#ffce9e', shade: '#ff8f73',
            icon: 'M9 6a3.5 3.5 0 1 1-7 0a3.5 3.5 0 1 1 7 0M9 18a3.5 3.5 0 1 1-7 0a3.5 3.5 0 1 1 7 0M8 8L22 21M8 16L22 3' },
        { name: 'Export', action: 'New copy', time: 6.72, color: '#83f4db', shade: '#38d4a2',
            icon: 'M8 8H22V22H8ZM4 16H2V2H16V4M13 12L18 15L13 18Z' },
    ];
    const column = 752, pitch = 408, sw = 726, sh = 300;
    const ink = '#041825';
    // Original landscape negatives. Backlight, ridgelines and reflections are
    // painted just once, then reused as textures at different depths of field.
    function landscape(c, id) {
        const tint = shots[id % 3].color;
        const x = id % 2 ? 151 : 577, y = 105 + 17 * cos(id);
        box(c, 0, 0, sw, sh, 0, grad(c.createLinearGradient(0, 0, 0, sh),
            '#08172c', '#2d5670', tint, '#0d2432'));
        glow(c, x, y, 244, tint + 'ce');
        for (const [u, v, a] of particles) {
            c.fillStyle = '#f5fafc99';
            c.fillRect(u * sw, v * 129, 2 * a, 2 * a);
        }
        box(c, x - 54, y - 54, 108, 108, 54, '#fff7de');
        const horizon = 215;
        for (let layer = 0; layer < 4; layer++) {
            c.beginPath();
            for (let u = 0; u <= sw; u += 2) {
                const a = id * 17 + 6 * layer + u / 65;
                const height = 125 + layer * 26 + 24 * sin(a) + 15 * cos(2.4 * a)
                    + 7 * sin(4.8 * a) + 4 * cos(11 * a) + 4 * random();
                c.lineTo(u, min(height, horizon));
            }
            c.lineTo(sw, horizon);
            c.lineTo(0, horizon);
            c.fillStyle = ['#36546b99', '#1e435b', '#112e45', '#071b30'][layer];
            c.fill();
        }
        box(c, 0, horizon, sw, sh - horizon, 0,
            grad(c.createLinearGradient(0, horizon, 0, sh), '#47758b', '#102f4b', '#061827'));
        for (let i = 0; i < 220; i++) {
            const v = random() * 85;
            box(c, x + (random() - .5) * (60 + v) - 15, horizon + v, 4 + random() * 33, 1, .5, tint + 'ad');
        }
        for (const side of [-1, 1]) {
            c.save();
            if (side < 0) { c.translate(sw, 0); c.scale(-1, 1); }
            for (let i = 0; i < 64; i++) {
                const u = i * 4, h = (1 - i / 65) * (60 + 190 * random());
                c.fillStyle = '#041220';
                for (let k = 0; k < 6; k++) {
                    const w = h * (.05 + .018 * k), top = sh - h + h * .137 * k;
                    c.beginPath();
                    c.moveTo(u, top);
                    c.lineTo(u + w, top + h * .35);
                    c.lineTo(u - w, top + h * .35);
                    c.fill();
                }
            }
            c.restore();
        }
    }

    function strip(id) {
        const c = canvas(column, pitch);
        const tint = shots[id % 3].color;
        box(c, 0, 0, column, pitch, 0, grad(c.createLinearGradient(0, 0, 0, pitch),
            '#486174', '#152735', '#081422', '#122133', '#354655'));
        for (const y of [0, pitch - 4]) {
            box(c, 0, y, column, 4, 0, '#02080e');
            box(c, 0, y + 4, column, 1, 0, '#7e98a7');
        }
        for (const y of [12, pitch - 34]) {
            for (let i = 0; i < 16; i++) {
                const x = 8 + i * 47;
                box(c, x - 1, y, 33, 24, 5, '#8298a9');
                box(c, x - 1, y - 1, 33, 24, 5, '#010811');
                box(c, x + 1, y + 1, 29, 20, 4,
                    grad(c.createLinearGradient(0, y, 0, y + 22), '#698699', '#d8eff9', '#afc5ce'));
            }
        }
        for (const y of [50, pitch - 39]) {
            text(c, 'FC  35MM', 59, y, 12, tint, 2, 'Mono');
            text(c, '0' + (id + 1) + ' A', column - 46, y, 13, tint, 2, 'Mono');
            for (let i = 0; i < 31; i++) {
                box(c, column / 2 - 76 + i * 5, y - 9, i % 3 + 1, 9, 0, tint + 'af');
            }
        }
        c.save();
        c.translate(13, 54);
        landscape(c, id);
        c.restore();
        return c;
    }

    function face(id, reverse, progress = 0) {
        const c = canvas(sw, sh);
        const { name, action, color, shade, icon } = shots[id];
        if (!reverse) {
            landscape(c, id);
            box(c, 0, 0, sw, sh, 0, grad(c.createLinearGradient(0, 0, sw, 0),
                '#03102053', '#041224cc', '#021125ae', '#06112460'));
            const size = id ? 134 : 104;
            c.font = '770 ' + size + 'px Display';
            c.letterSpacing = -size * .032 + 'px';
            const x = (sw - c.measureText(name).width - 127) / 2;
            c.save();
            c.translate(x, 98);
            c.scale(4.65, 4.65);
            c.strokeStyle = color;
            c.lineWidth = 2;
            c.lineCap = c.lineJoin = 'round';
            c.stroke(new Path2D(icon));
            c.restore();
            text(c, name, sw / 2 + 63, 150 + size * .34, size);
            return c;
        }
        box(c, 0, 0, sw, sh, 0, grad(c.createLinearGradient(0, 0, 134, sh), color, color, shade));
        for (let i = 0; i < 23; i++) {
            c.beginPath();
            c.moveTo(-8, 194 + i * 6);
            c.bezierCurveTo(193, 362 + i * 6, 506, 400 - i * 4, sw + 5, 139 + i * 7);
            c.strokeStyle = '#0814302c';
            c.lineWidth = 1.4;
            c.stroke();
        }
        text(c, action, sw / 2, id === 2 ? 114 : 143, [116, 104, 98][id], ink);
        const p = ease(.12, .78, progress);
        if (id === 0) {
            for (let i = -2; i <= 2; i++) {
                const x = sw / 2 + 93 * i;
                const y = i ? 186 - 9 * p : 186 + 8 * p;
                box(c, x - 39, y, 78, 50, 9, i ? ink : '#ff9f7d');
                text(c, '0' + (i + 3), x, y + 35, 29, i ? white : ink, 0, 'Mono');
            }
            c.globalAlpha = p;
            text(c, 'FILLER', sw / 2, 268, 20, ink, 1, 'Mono');
        } else if (id === 1) {
            const start = 147 + 116 * p;
            for (let i = 0; i < 61; i++) {
                const x = 153 + i * 7;
                const h = 3 + 17 * abs(sin(i * .37) * cos(i * .89)) + 6 * sin(i * .17) ** 2;
                box(c, x, 211 - h, 4.5, h * 2, 2, x < start ? '#04182546' : ink);
            }
            for (const x of [start, 584]) {
                const dx = x === start ? 1 : -1;
                box(c, x - 3, 177, 6, 68, 2, ink);
                for (const y of [177, 239]) box(c, x - 3 + min(0, dx * 12), y, 18, 6, 2, ink);
            }
        } else {
            // All five sources stay in place as the selected episodes form a separate file.
            text(c, 'Originals', 176, 178, 34, ink, -.6, 'Medium');
            text(c, 'Fan cut', 188, 241, 34, ink, -.6, 'Medium');
            for (let i = 0; i < 5; i++) {
                const x = 303 + 69 * i;
                box(c, x - 31, 144, 62, 46, 7, i === 2 ? '#ff9f7d' : ink);
                text(c, '0' + (i + 1), x, 176, 27, i === 2 ? ink : white, 0, 'Mono');
            }
            box(c, 272, 207, 269, 46, 8, '#04182536');
            for (const [i, number] of [1, 2, 4, 5].entries()) {
                const copy = ease(i * .1, .38 + i * .1, progress);
                const x = 272 + i * 67.25;
                c.globalAlpha = copy;
                box(c, x, 207, 67.25, 46, [i ? 0 : 8, i === 3 ? 8 : 0, i === 3 ? 8 : 0, i ? 0 : 8], ink);
                if (i) box(c, x - 1, 215, 2, 30, 1, '#71daca');
                text(c, '0' + number, x + 34, 239, 27, white, 0, 'Mono');
            }
        }
        return c;
    }

    // Project the film and both sides of its rotating frames with one camera.
    const screen = document.createElement('canvas');
    screen.width = 2 * W;
    screen.height = 2 * H;
    const gl = screen.getContext('webgl2', { alpha: false, antialias: true });
    if (!gl) throw Error('WebGL 2 is required for the filmstrip.');
    const program = gl.createProgram();
    function shader(type, src) {
        const s = gl.createShader(type);
        gl.shaderSource(s, '#version 300 es\n' + src);
        gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
        gl.attachShader(program, s);
    }
    shader(gl.VERTEX_SHADER, `
        uniform vec3 origin, u, v, angles;
        uniform float eye;
        out vec2 uv, position;
        mat2 rotate(float a) {
            return mat2(cos(a), sin(a), -sin(a), cos(a));
        }
        void main() {
            uv = vec2(gl_VertexID & 1, gl_VertexID >> 1);
            vec3 p = origin + u * (uv.x - .5) + v * (uv.y - .5);
            position = p.xy;
            p.xz = rotate(angles.x) * p.xz;
            p.yz = rotate(angles.y) * p.yz;
            p.xy = rotate(angles.z) * p.xy;
            gl_Position = vec4(p.xy * vec2(1180./480., -1180./252.), 0., eye - p.z);
        }
    `);
    shader(gl.FRAGMENT_SHADER, `
        precision highp float;
        in vec2 uv, position;
        uniform sampler2D tex;
        uniform float travel, time, light, shine;
        uniform bool background;
        out vec4 outputColor;
        uniform sampler2D logo;
        vec3 negative() {
            vec2 grid = (position + vec2(travel, 0.)) / vec2(752.,408.) + .5;
            vec2 index = floor(grid) - vec2(6., 0.);
            vec2 cell = fract(grid);
            vec2 tile = mod(vec2(index.x + index.y, floor(grid.x/3.) + index.y * 2.), 3.);
            vec2 coord = (tile + cell) / 3.;
            vec3 film = textureGrad(tex, coord, dFdx(grid)/3., dFdy(grid)/3.).rgb;
            float focus = 1. - smoothstep(204., 271., abs(position.y));
            float falloff = smoothstep(380., 560., abs(position.x));
            film *= .26 + .74 * focus * (1. - .59 * falloff);
            float glint = max(0., 1. - abs(position.x + position.y * .45 - sin(time * 3.) * 520.) / 107.);
            film += vec3(.13,.19,.25) * glint * glint;
            if (time < 8.14) return film;

            // Sample the app icon on a grid of individual film frames.
            vec2 p = index * vec2(9.4,5.1);
            float pulse = time - 8.14 - .0033 * length(p);
            float on = smoothstep(0., .35, pulse);
            float off = smoothstep(.42, .93, pulse);
            float build = smoothstep(8.78, 9.55, time);
            float noise = fract(sin(dot(index, vec2(83.21, 17.88))) * 11234.);
            float border = smoothstep(.02,.045,min(cell.x, 1.-cell.x)) *
                           smoothstep(.12,.16,min(cell.y, 1.-cell.y));
            vec3 sky = mix(vec3(.02,.5,.95), vec3(.44,.94,1.), noise);
            float glyph = texture(logo, p / 360. + .5).a;
            film += on * (1. - off) * sky * (.15 + .85 * border);
            vec3 pixel = mix(sky,vec3(.94,.99,1.),build) * (.48 + .52 * border) * (.78 + .22 * noise);
            film = mix(film, pixel, glyph * on);
            return mix(film, vec3(.016,.063,.098), build * (1.-glyph));
        }
        void main() {
            if (background) {
                outputColor = vec4(negative(),1.);
            } else {
                vec3 rgb = texture(tex,uv).rgb;
                float d = max(0., 1. - 2.6 * abs(uv.x + uv.y * .32 - shine));
                rgb = rgb * light + vec3(.84,.9,1.) * (.09 * d*d + .07 * pow(d,18.));
                outputColor = vec4(rgb,1.-smoothstep(8.35,8.74,time));
            }
        }
    `);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    const loc = Object.fromEntries(['origin', 'u', 'v', 'angles', 'eye', 'travel', 'time', 'background', 'logo', 'light', 'shine']
        .map(k => [k, gl.getUniformLocation(program, k)]));
    function texture(c, tex = gl.createTexture()) {
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c.canvas);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        for (const wrap of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) {
            gl.texParameteri(gl.TEXTURE_2D, wrap, gl.CLAMP_TO_EDGE);
        }
        gl.generateMipmap(gl.TEXTURE_2D);
        return tex;
    }
    const mask = canvas(360, 360);
    mark(mask, 0, 0, 360, 0);
    gl.activeTexture(gl.TEXTURE1);
    texture(mask);
    gl.uniform1i(loc.logo, 1);
    gl.activeTexture(gl.TEXTURE0);
    const atlas = canvas(column * 3, pitch * 3, 1);
    for (let i = 0; i < 9; i++) {
        atlas.drawImage(strip(i).canvas, i % 3 * column, Math.floor(i / 3) * pitch, column, pitch);
    }
    const reel = texture(atlas);
    const edge = canvas(sw, 8);
    box(edge, 0, 0, sw, 8, 0, grad(edge.createLinearGradient(0, 0, 0, 8), '#bef2ff', '#203853', '#071b30'));
    const rim = texture(edge);
    for (const [i, s] of shots.entries()) {
        s.front = texture(face(i, false));
        s.back = texture(face(i, true, 1));
    }
    function plane(tex, center, u, v, light = 1, shine = -1) {
        gl.bindTexture(gl.TEXTURE_2D, tex);
        gl.uniform3fv(loc.origin, center);
        gl.uniform3fv(loc.u, u);
        gl.uniform3fv(loc.v, v);
        gl.uniform1f(loc.light, light);
        gl.uniform1f(loc.shine, shine);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
    function flip(id, t, travel) {
        const s = shots[id];
        const x = id * 3 * column - travel;
        const age = t - s.time;
        const lift = ease(-.63, -.18, age) * (1 - ease(1.29, 1.7, age));
        const z = 10 * lift;
        const a = ease(0, .44, age) * PI;
        const sy = sin(a), dy = cos(a), rear = dy < 0;
        const progress = ramp(.31, 1.26, age);
        if (rear && s.progress !== progress) {
            texture(face(id, true, progress), s.back);
            s.progress = progress;
        }
        plane(rim, [x, dy * sh / 2, z + sy * sh / 2], [sw, 0, 0], [0, sy * 8, -dy * 8], .8);
        plane(rear ? s.back : s.front, [x, (rear ? sy : -sy) * 4, z + abs(dy) * 4],
            [sw, 0, 0], [0, abs(dy) * sh, (rear ? -sy : sy) * sh],
            (.56 + .44 * lift) * (1 - sy * .39), mix(-.5, 1.85, ramp(-.55, 1.42, age)));
    }
    function reelShot(t) {
        const first = ease(3.43, 4.02, t), second = ease(5.75, 6.34, t);
        const travel = (first + second) * column * 3;
        const fly = sin(first * PI) + sin(second * PI);
        const enter = 1 - out(ramp(1.33, 1.89, t));
        const pull = ease(8.12, 9.62, t);
        const angle = (1 - ease(8.12, 9.35, t)) * (1 - first * 2 + second * 2);
        const eye = mix(1140 + 365 * fly + 1280 * enter + 27 * sin(t * 3), 1180, pull) * pow(80, pull);
        gl.uniform3f(loc.angles, (.14 + .08 * sin(t * 3)) * angle, -.095 * angle + .14 * fly,
            angle * (.051 + .023 * cos(t * 2.5)) + .31 * enter - .32 * sin(pull * PI));
        gl.uniform1f(loc.travel, travel);
        gl.uniform1f(loc.time, t);
        gl.uniform1f(loc.eye, eye);
        gl.uniform1i(loc.background, 1);
        plane(reel, [0, 0, 0], [2 * eye, 0, 0], [0, 1.6 * eye, 0]);
        gl.uniform1i(loc.background, 0);
        if (t < 8.74) {
            gl.enable(gl.BLEND);
            gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
            for (let i = 0; i < 3; i++) {
                if (abs(i * column * 3 - travel) < eye * .6 + sw / 2) flip(i, t, travel);
            }
            gl.disable(gl.BLEND);
        }
        g.drawImage(screen, 0, 0, W, H);
        g.fillStyle = grad(g.createRadialGradient(cx, cy, 170, cx, cy, 540),
            '#02091400', '#02091400', '#020914b0');
        g.fillRect(0, 0, W, H);
    }
    function burst(age, color, flip = false) {
        const u = age / .63;
        if (u <= 0 || u >= 1) return;
        g.save();
        g.globalCompositeOperation = 'lighter';
        for (const [a, velocity, size, offset] of particles) {
            const p = ramp(offset * .21, 1, u);
            const r = (flip ? 205 : 32) + (150 + 496 * velocity) * (1 - (1 - p) ** 2);
            const x = cos(tau * a) * r, y = sin(tau * a) * r * .69;
            const strength = flip ? ease(142, 174, max(abs(x) * .46, abs(y))) : 1;
            if (!strength || !p) continue;
            g.save();
            g.globalAlpha = strength * (1 - p) * (.3 + .68 * velocity);
            g.translate(cx + x, cy + y);
            g.rotate(Math.atan2(y, x));
            const length = 1 + (flip ? 24 : 75) * (1 - p) ** 4 * velocity;
            g.fillStyle = size > .82 ? white : color;
            g.fillRect(-length, -size, length, size * 2 + .5);
            if (size > .82) glow(g, 0, 0, 7, color + '70');
            g.restore();
        }
        g.restore();
    }
    function draw(t) {
        if (t < 1.43) title(t);
        if (t > 1.17 && t < 1.43) {
            const radius = 12 * exp(4 * ramp(1.17, 1.43, t));
            g.save();
            g.beginPath();
            g.roundRect(cx - radius, cy - .57 * radius, 2 * radius, 1.14 * radius, .135 * radius);
            g.clip();
            g.save();
            const scale = min(1, radius / cx);
            g.translate(cx * (1 - scale), cy * (1 - scale));
            g.scale(scale, scale);
            reelShot(t);
            g.restore();
            g.strokeStyle = '#8eeaff';
            g.lineWidth = 5;
            g.stroke();
            g.restore();
        } else if (t >= 1.43 && t < 9.89) {
            reelShot(t);
        }
        if (t >= 9.48) title(t);
        burst(t - 1.31, '#63f4e4');
        for (const s of shots) burst(t - s.time - .23, s.color, true);
        burst(t - 9.57, blue, true);
    }
    window.frame = t => {
        const fast = [1.4, 2.3, 3.72, 4.62, 6.05, 6.94, 8.71, 9.12, 10.28]
            .some(peak => abs(t - peak) < .32);
        const samples = !fast ? 1 : (t < 1.5 || t > 8.25 && t < 9.2) ? 5 : 3;
        for (let i = 0; i < samples; i++) {
            draw(t + ((i + .5) / samples - .5) * .76 / fps);
            film.globalAlpha = 1 / (i + 1);
            film.drawImage(g.canvas, 0, 0, W, H);
        }
        return film.canvas.toDataURL();
    };
}

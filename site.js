{
  const $ = (s) => document.querySelector(s);

  // Metal beams behind the title, fanned out from one point.
  const NS = 'http://www.w3.org/2000/svg';
  const fan = $('#fan');
  [-66, -58, -50.5, -43.5, -37, -31, -25.5, -20.5].forEach((deg, i) => {
    const g = document.createElementNS(NS, 'g');
    g.setAttribute('transform', `rotate(${deg})`);
    g.setAttribute('opacity', (0.28 + i * 0.09).toFixed(2));
    const r = document.createElementNS(NS, 'rect');
    r.setAttribute('x', 700); r.setAttribute('y', -46);
    r.setAttribute('width', 2600); r.setAttribute('height', 92);
    g.append(r); fan.append(g);
  });

  // Startup screen
  const screen = $('#screen'), say = $('#say'), back = $('#back');
  const lines = {
    pick: 'Choose a disk to start from.',
    boot: 'Starting…',
    mac: 'macOS, as you left it. Restart to Android from the app.',
    android: 'Android 17, on the Mac itself. The next start opens macOS again.'
  };
  let timer = 0;
  const show = (on) => {
    screen.dataset.on = on;
    say.textContent = lines[on];
    back.hidden = on === 'pick' || on === 'boot';
  };
  const still = matchMedia('(prefers-reduced-motion:reduce)');
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-go]');
    if (!b) return;
    clearTimeout(timer);
    const to = b.dataset.go;
    if (to === 'pick' || still.matches) return show(to);
    show('boot');
    timer = setTimeout(() => show(to), 1250);
  });

  // Disk share: the dot sits at the true share of the disk.
  const split = $('#split'), rail = $('.rail'), MIN = 32;
  let total = 994;
  const draw = () => {
    const most = Math.round(total * 0.7);
    let android = Math.round(total * (1 - split.value / 1000));
    android = Math.min(most, Math.max(MIN, android));
    const p = 1 - android / total;
    split.value = Math.round(p * 1000);
    rail.style.setProperty('--p', split.value / 1000);
    $('#macGB').textContent = total - android;
    $('#andGB').textContent = android;
    split.setAttribute('aria-valuetext', `macOS ${total - android} GB, Android ${android} GB`);
  };
  split.addEventListener('input', draw);
  document.querySelectorAll('[data-size]').forEach((b) => b.addEventListener('click', () => {
    total = +b.dataset.size;
    document.querySelectorAll('[data-size]').forEach((x) => x.setAttribute('aria-pressed', x === b));
    draw();
  }));
  draw();
}

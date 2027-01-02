// The guide works without this file. It adds: the menu on a phone, light and dark, copy buttons, "On this page", and the search.
const one = (id) => document.getElementById(id);
const make = (tag, properties = {}) => Object.assign(document.createElement(tag), properties);

// Light and dark
one('theme').onclick = () => {
  const root = document.documentElement;
  const now = root.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  const change = () => { root.dataset.theme = now === 'dark' ? 'light' : 'dark'; };
  try { localStorage.setItem('docs_theme', now === 'dark' ? 'light' : 'dark'); } catch { /* a private window */ }
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (document.startViewTransition && !calm) document.startViewTransition(change); else change();
};

// The menu on a phone
const menu = one('menu'), opener = one('open-menu'), shade = one('shade');
const showMenu = (open) => {
  menu.classList.toggle('open', open);
  shade.hidden = !open;
  opener.setAttribute('aria-expanded', open);
  document.body.style.overflow = open ? 'hidden' : '';
  if (open) (menu.querySelector('[aria-current]') || menu.querySelector('a')).focus({ preventScroll: true });
  else if (menu.contains(document.activeElement)) opener.focus();
};
opener.onclick = () => showMenu(true);
shade.onclick = () => showMenu(false);
matchMedia('(min-width: 861px)').onchange = () => showMenu(false);
const current = menu.querySelector('[aria-current]');
if (current && current.offsetTop > menu.clientHeight - 80) menu.scrollTop = current.offsetTop - menu.clientHeight / 2;

// Wide tables scroll by themselves; commands can be copied
document.querySelectorAll('article table').forEach((table) => {
  const box = make('div', { className: 'table', tabIndex: 0 });
  table.replaceWith(box);
  box.append(table);
  if (box.scrollWidth <= box.clientWidth) box.removeAttribute('tabindex');
});
document.querySelectorAll('article pre').forEach((pre) => {
  const box = make('div', { className: 'code' }), button = make('button', { className: 'copy', type: 'button', textContent: 'Copy' });
  pre.replaceWith(box);
  box.append(pre, button);
  button.onclick = async () => {
    try { await navigator.clipboard.writeText(pre.innerText.trimEnd()); button.textContent = 'Copied'; } catch { button.textContent = 'Failed'; }
    clearTimeout(button.timer);
    button.timer = setTimeout(() => { button.textContent = 'Copy'; }, 1600);
  };
});

// "On this page"
const heads = [...document.querySelectorAll('article :is(h2, h3)[id]')];
if (heads.length > 2) {
  const list = one('on-page').querySelector('ul');
  const links = heads.map((head) => {
    const line = make('li', { className: head.tagName === 'H3' ? 'sub' : '' });
    const link = make('a', { href: `#${head.id}`, textContent: head.textContent });
    line.append(link);
    list.append(line);
    return link;
  });
  one('on-page').hidden = false;
  const mark = () => {
    let here = heads.filter((head) => head.getBoundingClientRect().top < 120).length - 1;
    if (innerHeight + scrollY >= document.documentElement.scrollHeight - 4) here = heads.length - 1;
    links.forEach((link, i) => link.classList.toggle('here', i === here));
  };
  addEventListener('scroll', mark, { passive: true });
  mark();
}
heads.forEach((head) => {
  const link = make('a', { className: 'link', href: `#${head.id}`, textContent: '#' });
  link.setAttribute('aria-label', `Link to: ${head.textContent}`);
  head.append(link);
});

// Search: every part of every page below its own heading
const box = one('search'), words = one('words'), found = one('found'), none = one('found-none');
// Arabic letters that people write in two ways count as one, like in the bot
const plain = (text) => text.toLowerCase().replace(/[\u064B-\u0652\u0640]/g, '').replace(/[أإآ]/g, 'ا').replace(/ة/g, 'ه').replace(/ى/g, 'ي');
let parts;
const load = async () => {
  const pages = await (await fetch('search.json')).json();
  return pages.filter(({ url }) => url !== 'index.html').flatMap(({ url, title, text }) => { // the first page only repeats the others
    const html = new DOMParser().parseFromString(text.replace(/\{%[\s\S]*?%\}/g, ''), 'text/html');
    const list = [{ url, title, page: '', text: '' }];
    for (const piece of html.body.children) {
      if (/^H[23]$/.test(piece.tagName)) list.push({ url: `${url}#${piece.id}`, title: piece.textContent, page: title, text: '' });
      else {
        const small = [...piece.querySelectorAll('td, th, li, p, .chat > div')];
        list[list.length - 1].text += ` ${(small.length ? small : [piece]).map((x) => x.textContent).join(' ')}`;
      }
    }
    return list.map((part) => ({ ...part, text: part.text.replace(/\s+/g, ' ').trim() }));
  });
};
const withMarks = (text, wanted) => { // the text as nodes, never as HTML
  const box = document.createDocumentFragment(), low = plain(text);
  if (low.length !== text.length) { box.append(text); return box; }
  for (let at = 0; at < text.length;) {
    const next = wanted.map((word) => [low.indexOf(word, at), word.length]).filter(([i]) => i >= 0).sort((a, b) => a[0] - b[0] || b[1] - a[1])[0];
    if (!next) { box.append(text.slice(at)); break; }
    box.append(text.slice(at, next[0]), make('mark', { textContent: text.slice(next[0], next[0] + next[1]) }));
    at = next[0] + next[1];
  }
  return box;
};
const choose = (line) => {
  found.querySelector('.here')?.classList.remove('here');
  line?.classList.add('here');
  line?.scrollIntoView({ block: 'nearest' });
};
const look = async () => {
  const wanted = plain(words.value).split(/\s+/).filter(Boolean);
  try { parts = await (parts ||= load()); } catch { parts = undefined; none.textContent = 'The search could not be loaded. Please try again.'; return; }
  if (plain(words.value).split(/\s+/).filter(Boolean).join() !== wanted.join()) return; // typed on meanwhile
  const points = (part) => wanted.reduce((sum, word) => {
    const title = plain(part.title), in_page = plain(part.page);
    const score = (title.includes(word) ? 10 : 0) + (in_page.includes(word) ? 2 : 0) + (plain(part.text).includes(word) ? 1 : 0);
    return score && sum !== null ? sum + score : null;
  }, 0);
  const best = wanted.length ? parts.map((part) => [points(part), part]).filter(([score]) => score).sort((a, b) => b[0] - a[0]).slice(0, 12) : [];
  found.replaceChildren(...best.map(([, part]) => {
    const line = make('li'), link = make('a', { href: part.url }), small = make('small');
    const places = wanted.map((word) => plain(part.text).indexOf(word)).filter((i) => i >= 0);
    const near = places.length ? Math.min(...places) - 40 : 0;
    const from = near > 0 ? part.text.indexOf(' ', near) + 1 : 0; // not in the middle of a word
    const to = part.text.length > from + 130 ? part.text.lastIndexOf(' ', from + 130) : part.text.length;
    link.append(withMarks(part.page ? `${part.page}: ${part.title}` : part.title, wanted));
    small.append(withMarks((from ? '… ' : '') + part.text.slice(from, to) + (to < part.text.length ? ' …' : ''), wanted));
    link.append(small);
    link.onpointermove = () => choose(link);
    link.onclick = () => box.close();
    line.append(link);
    return line;
  }));
  choose(found.querySelector('a'));
  none.textContent = wanted.length && !best.length ? 'Nothing found. Try another word.' : '';
};
const openSearch = () => { if (!box.open) { showMenu(false); box.showModal(); words.select(); look(); } };
one('open-search').onclick = openSearch;
words.oninput = look;
box.onclick = (event) => { if (event.target === box) box.close(); };
words.onkeydown = (event) => {
  if (event.key === 'Enter') { event.preventDefault(); found.querySelector('.here')?.click(); return; }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
  event.preventDefault();
  const lines = [...found.querySelectorAll('a')], at = lines.findIndex((line) => line.classList.contains('here'));
  choose(lines[(at + (event.key === 'ArrowDown' ? 1 : -1) + lines.length) % lines.length]);
};
addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && menu.classList.contains('open')) showMenu(false);
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName);
  if ((event.key === '/' && !typing) || (event.key.toLowerCase() === 'k' && (event.ctrlKey || event.metaKey))) { event.preventDefault(); openSearch(); }
});

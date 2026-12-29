(() => {
  // 样式只影响容器所在的网格，React 节点、输入框和上传控件都留在原处。
  const key = 'finalmate.desk.v1:' + location.pathname;
  window.finalMateDesk?.dispose();
  const controller = new AbortController();
  const listen = (node, type, fn, opts = {}) => node.addEventListener(type, fn, {...opts, signal: controller.signal});
  const defaults = [['upload', 'example', 'study'], ['library', 'files', 'topics', 'preview', 'settings']];
  const names = defaults.flat();
  const small = matchMedia('(max-width: 880px)');
  let root, items = [], state, drag, frame, scrollFrame, target;
  const read = () => {
    let saved = {};
    try {saved = JSON.parse(localStorage.getItem(key)) || {};} catch {}
    if (typeof saved !== 'object' || Array.isArray(saved)) saved = {};
    const valid = a => Array.isArray(a) && a.length === names.length && names.every(n => a.includes(n));
    if (!Array.isArray(saved.lanes) || saved.lanes.length !== 2 || !saved.lanes.every(Array.isArray)
        || !valid(saved.lanes.flat())) saved.lanes = defaults.map(a => [...a]);
    if (!valid(saved.mobile)) saved.mobile = names.slice();
    if (!Array.isArray(saved.closed)) saved.closed = [];
    return saved;
  };
  state = read();
  const save = () => {
    try {localStorage.setItem(key, JSON.stringify(state));} catch {}
    layout();
  };
  const lanes = () => small.matches ? [state.mobile] : state.lanes;
  const lookup = name => items.find(i => i.name === name);
  const getItem = node => items.find(i => i.handle.contains(node));
  const gap = () => parseInt(getComputedStyle(root).columnGap) || 20;
  function layout() {
    if (!root?.isConnected) return;
    const sets = lanes();
    for (const item of items) {
      const closed = state.closed.includes(item.name);
      item.card.toggleAttribute('data-fm-closed', closed);
      item.handle.querySelector('.fm-fold').setAttribute('aria-expanded', String(!closed));
      item.outer.dataset.fmCol = String(sets.findIndex(a => a.includes(item.name)));
    }
    // 分开读取高度和写入偏移，避免布局反复计算。最外层网格自动撑开到较高一列。
    const spacing = gap();
    const sizes = new Map(items.map(i => [i, i.outer.getBoundingClientRect().height]));
    for (const lane of sets) {
      let y = 0;
      for (const name of lane) {
        const item = lookup(name);
        if (!item) continue;
        item.outer.style.setProperty('--fm-y', y + 'px');
        y += Math.ceil(sizes.get(item)) + spacing;
      }
    }
  }
  const resize = new ResizeObserver(layout);
  function connect() {
    const desk = document.querySelector('.st-key-fmDesk');
    if (!desk) return;
    const handles = [...desk.querySelectorAll('.fm-handle[data-panel]')].filter(h => names.includes(h.dataset.panel));
    if (!handles.length) return;
    const block = desk.matches('[data-testid="stVerticalBlock"]') ? desk : desk.querySelector('[data-testid="stVerticalBlock"]');
    if (!block || !block.contains(handles[0])) return;
    const next = handles.map(handle => {
      const name = handle.dataset.panel;
      const card = handle.closest('.st-key-fm-panel-' + name);
      let outer = card;
      while (outer && outer.parentElement !== block) outer = outer.parentElement;
      return {name, handle, card, outer};
    });
    if (next.some(i => !i.outer) || new Set(next.map(i => i.outer)).size !== next.length) return;
    if (next.length === items.length && next.every((i,n) => i.handle === items[n].handle && i.outer === items[n].outer)) return;
    cancel();
    resize.disconnect();
    root = block;
    root.setAttribute('data-fm-desk','');
    items = next;
    for (const item of items) {
      item.outer.dataset.fmItem = item.name;
      resize.observe(item.outer);
    }
    layout();
  }
  function move(name, col, before) {
    if (before === name) return;
    const sets = lanes();
    for (const lane of sets) {
      const at = lane.indexOf(name);
      if (at >= 0) lane.splice(at, 1);
    }
    const dest = sets[col];
    const at = dest.indexOf(before);
    dest.splice(at < 0 ? dest.length : at, 0, name);
    save();
  }
  function cancel() {
    if (!drag) return;
    cancelAnimationFrame(scrollFrame);
    drag.item.outer.removeAttribute('data-fm-moving');
    drag.ghost?.remove();
    drag.marker?.remove();
    document.body.classList.remove('fm-grabbed');
    drag = target = null;
  }
  function position() {
    const {x,y,item,ghost,marker} = drag;
    const bounds = root.getBoundingClientRect();
    const columns = getComputedStyle(root).gridTemplateColumns.split(' ').map(parseFloat);
    const col = !small.matches && x > bounds.left + columns[0] + gap()/2 ? 1 : 0;
    const list = lanes()[col].map(lookup).filter(i => i && i !== item);
    const hit = list.find(i => {
      const box = i.outer.getBoundingClientRect();
      return y < box.top + box.height/2;
    });
    const top = hit ? hit.outer.getBoundingClientRect().top - gap()/2 :
      list.length ? list.at(-1).outer.getBoundingClientRect().bottom + gap()/2 : bounds.top;
    target = {col, before:hit?.name};
    Object.assign(ghost.style, {left:x+'px', top:y+'px'});
    Object.assign(marker.style, {top:top+'px', left:(col ? bounds.right - columns[1] : bounds.left)+'px',
                                width:columns[col]+'px'});
  }
  function autoScroll() {
    if (!drag?.ghost) return;
    const dy = drag.y < 68 ? -12 : drag.y > innerHeight - 68 ? 12 : 0;
    if (dy) {
      (root.closest('[data-testid="stMain"]') || document.scrollingElement).scrollBy(0,dy);
      position();
    }
    scrollFrame = requestAnimationFrame(autoScroll);
  }
  listen(document,'pointerdown',e => {
    if (drag || !e.isPrimary || e.button || e.target.closest('.fm-fold')) return;
    const item = getItem(e.target);
    if (!item) return;
    drag = {item, pointer:e.pointerId, x:e.clientX, y:e.clientY};
    item.handle.setPointerCapture(e.pointerId);
  });
  listen(document,'pointermove',e => {
    if (!drag || drag.pointer !== e.pointerId) return;
    if (!drag.ghost) {
      if (Math.hypot(drag.x-e.clientX,drag.y-e.clientY) < 6) return;
      drag.item.outer.setAttribute('data-fm-moving','');
      drag.ghost = document.createElement('div');
      drag.ghost.className = 'fm-ghost';
      drag.ghost.textContent = drag.item.handle.querySelector('.fm-panel-title').textContent;
      drag.marker = document.createElement('div');
      drag.marker.className = 'fm-marker';
      document.body.append(drag.ghost, drag.marker);
      document.body.classList.add('fm-grabbed');
      scrollFrame = requestAnimationFrame(autoScroll);
    }
    drag.x=e.clientX;
    drag.y=e.clientY;
    position();
  });
  listen(document,'pointerup',e => {
    if (!drag || drag.pointer !== e.pointerId) return;
    if (target) move(drag.item.name, target.col, target.before);
    cancel();
  });
  listen(document,'pointercancel',cancel);
  listen(document,'lostpointercapture',e => {if (drag?.pointer === e.pointerId) cancel();});
  listen(window,'blur',cancel);
  listen(small,'change',() => {cancel();layout();});
  listen(document,'click',e => {
    if (e.target.closest('.fm-status')) {
      const settings = lookup('settings');
      if (!settings) return;
      state.closed = state.closed.filter(n => n !== 'settings');
      save();
      const details = settings.card.querySelector('details');
      if (details && !details.open) details.querySelector('summary')?.click();
      settings.handle.scrollIntoView({block:'start'});
      details?.querySelector('summary')?.focus({preventScroll:true});
    } else if (e.target.closest('.fm-reset')) {
      cancel();
      state = {lanes:defaults.map(a => [...a]), mobile:names.slice(), closed:[]};
      save();
    } else if (e.target.closest('.fm-fold')) {
      const item = getItem(e.target);
      if (!item) return;
      const name = item.name;
      state.closed = state.closed.includes(name) ? state.closed.filter(n => n!==name) : [...state.closed,name];
      save();
    }
  });
  listen(document,'keydown',e => {
    if (e.key === 'Escape') {cancel();return;}
    const item = getItem(e.target);
    if (!item || !e.target.closest('.fm-grip') || !['ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(e.key)) return;
    e.preventDefault();
    const col = lanes().findIndex(a => a.includes(item.name));
    const visible = lanes()[col].filter(lookup);
    const i = visible.indexOf(item.name);
    if (e.key === 'ArrowUp' && i > 0) move(item.name,col,visible[i-1]);
    if (e.key === 'ArrowDown' && i < visible.length-1) move(item.name,col,visible[i+2]);
    if (!small.matches && e.key === 'ArrowLeft' && col === 1) move(item.name,0,lanes()[0].filter(lookup)[i]);
    if (!small.matches && e.key === 'ArrowRight' && col === 0) move(item.name,1,lanes()[1].filter(lookup)[i]);
    item.handle.scrollIntoView({block:'nearest'});
  });
  const observer = new MutationObserver(() => {
    if (!frame) frame=requestAnimationFrame(() => {frame=null;connect();});
  });
  observer.observe(document.body,{childList:true,subtree:true});
  window.finalMateDesk = {dispose(){
    cancel();
    controller.abort();
    observer.disconnect();
    resize.disconnect();
    cancelAnimationFrame(frame);
  }};
  connect();
})();

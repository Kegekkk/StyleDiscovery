import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const names = { anima: "Anima", moss: "MOSS" };
const ratings = { favorite: "收藏", like: "喜欢", pending: "待选", reject: "淘汰" };
const link = document.createElement("link");
link.rel = "stylesheet";
link.href = new URL("style-discovery.css", import.meta.url).href;
document.head.append(link);

async function readLibrary(space) {
    const res = await api.fetchApi("/style-discovery/catalog/" + space, { cache: "no-store" });
    if (!res.ok) throw new Error((await res.text()).slice(0, 130) || "无法加载画风库");
    return res.json();
}

function preview(item, original) {
    return original ? "ref" : item.cover || item.history[0] || (item.card ? "card" : "ref");
}

function url(item, view, full = false) {
    return api.apiURL("/style-discovery/preview?" +
        new URLSearchParams({ key: item.key, view, thumb: full ? "0" : "1" }));
}

function element(tag, cls, label) {
    const el = document.createElement(tag);
    el.className = cls;
    if (label != null) el.textContent = label;
    return el;
}

function image(item, view, full = false) {
    const img = element("img", "sd-photo");
    img.alt = item.name;
    img.draggable = false;
    if (!full) img.loading = "lazy";
    img.onerror = () => { img.alt = "预览加载失败"; };
    img.src = url(item, view, full);
    return img;
}

function modal(cls) {
    const dialog = element("dialog", "sd-ui " + cls);
    document.body.append(dialog);
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    dialog.addEventListener("keydown", e => e.stopPropagation());
    dialog.addEventListener("pointerdown", e => {
        if (e.target === dialog) {
            const r = dialog.getBoundingClientRect();
            if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
                dialog.close();
        }
    });
    return dialog;
}

function zoom(item, view) {
    const dialog = modal("sd-zoom");
    dialog.append(image(item, view, true));
    dialog.title = "单击或按 Esc 关闭";
    dialog.onclick = () => dialog.close();
    dialog.showModal();
}

function filtered(items, filter, text) {
    const query = text.trim().toLowerCase();
    return items.filter(i => {
        const inGroup = filter === "recipes" ? i.blend : filter === "all" ? i.rating !== "reject" :
            filter === "blend" ? i.blend && i.rating !== "reject" : i.rating === filter;
        return inGroup && [i.name, i.source, "#" + i.id].some(v => v.toLowerCase().includes(query));
    });
}

function gallery(initial, apply) {
    const dialog = modal("sd-gallery");
    dialog.innerHTML = `
        <header>
            <strong>画风库</strong>
            <div class="sd-switch" data-tabs>
                <button data-space="anima">Anima</button><button data-space="moss">MOSS</button>
            </div>
            <input type="search" placeholder="搜索名称、文件名或编号" aria-label="搜索画风">
            <button data-reload title="重新读取本地画风库">刷新</button>
            <button class="sd-close" aria-label="关闭">×</button>
        </header>
        <div class="sd-tools">
            <div class="sd-switch" data-filters>
                <button data-group="all">全部</button><button data-group="favorite">★ 收藏</button>
                <button data-group="like">喜欢</button><button data-group="blend">融合</button>
                <button data-group="pending">待选</button><button data-group="reject">淘汰</button>
            </div>
            <span data-count></span>
            <div class="sd-switch" data-display>
                <button data-original="0">效果</button><button data-original="1">原图</button>
            </div>
        </div>
        <div class="sd-body">
            <div class="sd-grid"></div>
            <aside>
                <button class="sd-focus" title="查看大图"></button>
                <div class="sd-detail"></div>
                <div class="sd-strip"></div>
                <div class="sd-caption">输出参考原图 · 双击卡片可直接应用</div>
                <button class="sd-primary" data-apply>应用画风</button>
            </aside>
        </div>`;
    const find = s => dialog.querySelector(s);
    const grid = find(".sd-grid"), search = find("input"), applyBtn = find("[data-apply]");
    const focus = find(".sd-focus"), strip = find(".sd-strip"), detail = find(".sd-detail");
    const recipes = initial.filter === "recipes";
    const caption = find(".sd-caption");
    if (recipes) {
        find("header strong").textContent = "载入融合配方";
        find("[data-filters]").hidden = true;
        caption.textContent = "选择一条融合记录";
        applyBtn.textContent = "载入配方并替换当前画风";
    }
    let { space, filter, text, original, key } = initial;
    let items = [], list = [], current, view, version = 0;
    search.value = text;

    function choose() {
        if (!current || applyBtn.disabled) return;
        apply({ space, filter, text, original, items, selected: current });
        dialog.close();
    }

    function show(v) {
        view = v;
        focus.replaceChildren(image(current, v));
        for (const el of strip.children) el.classList.toggle("sd-active", el.dataset.view === String(v));
    }

    function select(item, reveal = false) {
        current = item;
        key = item?.key;
        applyBtn.disabled = !item || (recipes && !item.layers?.length);
        focus.disabled = !item;
        grid.querySelector(".sd-active")?.classList.remove("sd-active");
        strip.replaceChildren();
        detail.replaceChildren();
        focus.replaceChildren();
        if (recipes) caption.textContent = "";
        if (!item) return;
        const active = grid.children[list.indexOf(item)];
        active.classList.add("sd-active");
        if (reveal) active.scrollIntoView({ block: "nearest" });
        const title = element("strong", "", item.name);
        title.title = item.name;
        detail.append(title, element("span", "", "#" + item.id + "  ·  " + ratings[item.rating] +
            "  ·  " + item.history.length + " 张成图" + (item.blend ? "  ·  融合" : "")));
        if (recipes) {
            if (!item.layers) {
                caption.textContent = item.recipe_error || "配方不可用，请更新插件并重启 ComfyUI";
            } else {
                const from = item.layers[0].key.split(":")[0];
                const line = item.layers.map(l => "#" + l.key.split(":")[1] + " × " + l.weight).join("  +  ");
                caption.textContent = (from === space ? "源图" : "跨库源图 · " + names[from]) + "  " + line;
            }
        }
        const views = ["ref", ...(item.card ? ["card"] : []), ...item.history];
        for (const v of views) {
            const b = element("button", "");
            b.dataset.view = v;
            const label = v === "ref" ? "原图" : v === "card" ? "卡面" : v === item.cover ? "封面" : "#" + v;
            b.title = label;
            b.append(image(item, v), element("span", "", label));
            b.onclick = () => show(v);
            strip.append(b);
        }
        strip.scrollLeft = 0;
        show(preview(item, original));
        strip.querySelector(".sd-active")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }

    function render(message) {
        for (const btn of dialog.querySelectorAll("[data-space]"))
            btn.classList.toggle("sd-active", btn.dataset.space === space);
        for (const btn of dialog.querySelectorAll("[data-group]"))
            btn.classList.toggle("sd-active", btn.dataset.group === filter);
        for (const btn of dialog.querySelectorAll("[data-original]"))
            btn.classList.toggle("sd-active", Boolean(+btn.dataset.original) === original);
        list = filtered(items, filter, text);
        find("[data-count]").textContent = list.length + (recipes ? " 条融合记录" : " 个画风");
        grid.replaceChildren();
        if (!list.length) {
            grid.append(element("div", "sd-empty", message || (recipes ? "没有匹配的融合记录，试试切换画风库" :
                items.length ? "没有匹配的画风，试试其他筛选条件" : "这个画风库还是空的")));
        }
        const cards = document.createDocumentFragment();
        for (const item of list) {
            const b = element("button", "sd-card");
            b.title = item.name;
            const v = preview(item, original);
            b.append(image(item, v), element("span", "sd-name", item.name));
            if (item.rating === "favorite") b.append(element("span", "sd-star", "★"));
            if (!original && (v === "ref" || v === "card"))
                b.append(element("span", "sd-badge", v === "ref" ? "原图" : "卡面"));
            b.onclick = () => select(item);
            b.ondblclick = choose;
            cards.append(b);
        }
        grid.append(cards);
        grid.scrollTop = 0;
        select(list.find(i => i.key === key) || list[0], true);
    }

    async function load() {
        const request = ++version, previous = key;
        items = [];
        render("正在读取本地画风库…");
        try {
            const result = await readLibrary(space);
            if (request !== version || !dialog.open) return;
            items = result;
            key = previous;
            render();
        } catch (e) {
            if (request === version) render(e.message);
        }
    }

    find(".sd-close").onclick = () => dialog.close();
    find("[data-reload]").onclick = load;
    find("[data-tabs]").onclick = e => {
        const next = e.target.dataset.space;
        if (!next || next === space) return;
        space = next;
        filter = recipes ? "recipes" : "all";
        search.value = text = "";
        load();
    };
    find("[data-filters]").onclick = e => {
        if (e.target.dataset.group) { filter = e.target.dataset.group; render(); }
    };
    find("[data-display]").onclick = e => {
        if (e.target.dataset.original != null) { original = Boolean(+e.target.dataset.original); render(); }
    };
    search.oninput = () => { text = search.value; render(); };
    focus.onclick = () => zoom(current, view);
    applyBtn.onclick = choose;
    dialog.addEventListener("keydown", e => {
        if (e.target === search || !current) return;
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
            e.preventDefault();
            const delta = e.key === "ArrowLeft" ? -1 : 1;
            select(list[(list.indexOf(current) + delta + list.length) % list.length], true);
        }
    });
    dialog.showModal();
    load();
}

function hideValue(key) {
    key.hidden = true;
    key.options = { ...key.options, hidden: true };
    key.computeSize = () => [0, -4];
    key.computeLayoutSize = () => ({ minHeight: 0, maxHeight: 0, minWidth: 0 });
    key.draw = key.drawWidget = () => {};
}

function setupNode(node) {
    const key = node.widgets.find(w => w.name === "style_key");
    const strength = node.widgets.find(w => w.name === "strength");
    hideValue(key);

    const panel = element("div", "sd-ui sd-panel");
    panel.innerHTML = `
        <div class="sd-row"><span data-space></span><span class="sd-name"></span></div>
        <button class="sd-main" title="点击放大预览"></button>
        <div class="sd-row">
            <button data-toggle></button><span data-status></span>
            <button data-strength title="采用画风卡推荐强度"></button>
        </div>
        <div class="sd-row">
            <button data-prev title="上一个画风">‹</button>
            <button class="sd-primary">打开画风库</button>
            <button data-next title="下一个画风">›</button>
            <button data-random title="从当前筛选结果随机切换">随机</button>
        </div>`;
    const find = s => panel.querySelector(s);
    const main = find(".sd-main"), title = find(".sd-name"), hint = find("[data-status]");
    const toggle = find("[data-toggle]"), recommend = find("[data-strength]");
    let items = [], list = [], selected, request = 0;
    let space = "anima", filter = "all", text = "", original = false;
    function render(message) {
        find("[data-space]").textContent = names[space];
        title.textContent = title.title = selected?.name || "选择画风";
        const v = selected && preview(selected, original);
        main.replaceChildren(selected ? image(selected, v) : element("span", "", message || "点击浏览本地画风库"));
        main.title = selected ? "点击放大预览" : "打开画风库";
        toggle.disabled = !selected || (!selected.history.length && !selected.card);
        toggle.textContent = v === "ref" ? "原图 ⇄" : v === "card" ? "卡面 ⇄" : "效果 ⇄";
        toggle.title = "切换参考原图 / 生成效果，输出始终为原图";
        const context = filter === "blend" ? "融合" : ratings[filter] || (text ? "搜索" : "");
        hint.textContent = selected ? (list.indexOf(selected) + 1) + " / " + list.length +
            (context ? " · " + context : "") : "";
        recommend.hidden = selected?.recommended == null;
        recommend.textContent = "推荐 " + selected?.recommended;
        for (const b of panel.querySelectorAll("[data-prev],[data-next],[data-random]")) b.disabled = list.length < 2;
    }
    function setStyle(item) {
        request++;
        node.graph?.beforeChange?.();
        selected = item;
        key.value = item.key;
        key.callback?.(key.value);
        node.graph?.afterChange?.();
        node.setDirtyCanvas(true, true);
        render();
    }
    function open() {
        gallery({ space, filter, text, original, key: key.value }, result => {
            ({ space, filter, text, original, items } = result);
            list = filtered(items, filter, text);
            setStyle(result.selected);
        });
    }
    function move(n) {
        const index = list.indexOf(selected);
        if (list.length) setStyle(list[(index + n + list.length) % list.length]);
    }
    find(".sd-primary").onclick = open;
    main.onclick = () => selected ? zoom(selected, preview(selected, original)) : open();
    find("[data-prev]").onclick = () => move(-1);
    find("[data-next]").onclick = () => move(1);
    find("[data-random]").onclick = () => move(1 + Math.floor(Math.random() * (list.length - 1)));
    toggle.onclick = () => { original = !original; render(); };
    recommend.onclick = () => {
        node.graph?.beforeChange?.();
        strength.value = selected.recommended;
        strength.callback?.(strength.value);
        node.graph?.afterChange?.();
        node.setDirtyCanvas(true, true);
    };
    panel.addEventListener("pointerdown", e => e.stopPropagation());
    const dom = node.addDOMWidget("style_preview", "SD_PREVIEW", panel, {
        serialize: false, hideOnZoom: false, getMinHeight: () => 310,
    });
    dom.computeLayoutSize = () => ({ minHeight: 310, minWidth: 300 });
    node.setSize([Math.max(345, node.size[0]), Math.max(505, node.computeSize()[1])]);

    node.sdRestore = async () => {
        const token = ++request;
        selected = null;
        list = [];
        text = "";
        filter = "all";
        if (!key.value) { render(); return; }
        space = key.value.startsWith("moss:") ? "moss" : "anima";
        render("正在读取画风…");
        try {
            const result = await readLibrary(space);
            if (token !== request) return;
            items = result;
            selected = items.find(i => i.key === key.value);
            if (selected?.rating === "reject") filter = "reject";
            list = filtered(items, filter, text);
            render("该画风已移除或库已变更，点击重新选择");
        } catch (e) {
            if (token === request) render(e.message);
        }
    };
    render();
}

function setupMixer(node) {
    const recipe = node.widgets.find(w => w.name === "recipe");
    const adapter = node.widgets.find(w => w.name === "adapter");
    const family = () => String(adapter.value).startsWith("MOSS /") ? "moss" : "anima";
    hideValue(recipe);
    const panel = element("div", "sd-ui sd-mixer");
    panel.innerHTML = `
        <div class="sd-mix-head">
            <strong data-mode></strong><span data-count></span>
            <button data-toggle title="切换参考原图与历史成图">原图 ⇄</button>
            <button data-refresh title="刷新画风名称和预览">刷新</button>
        </div>
        <div class="sd-layers"></div>
        <div class="sd-mix-info"></div>
        <div class="sd-actions">
            <button class="sd-primary" data-add>＋ 添加画风</button>
            <button data-load>载入配方</button>
        </div>`;
    const find = s => panel.querySelector(s);
    const grid = find(".sd-layers"), status = find(".sd-mix-info");
    let layers = [], original = true, version = 0;
    let browse = null;
    const items = new Map();
    const remember = catalog => catalog.forEach(item => items.set(item.key, item));

    function describe() {
        const connected = name => node.inputs?.some(i => i.name === name && i.link != null);
        const value = name => node.widgets.find(w => w.name === name).value;
        const count = layers.filter(layer => layer.weight > 0).length;
        const character = connected("character") && value("character_strength") > 0;
        const hasModel = connected("model");
        const bypass = value("strength") === 0 || (!count && !character);
        const useRefs = hasModel && !bypass;
        const needsClip = useRefs && family() === "anima" && !connected("clip");
        const needsVae = useRefs && !connected("vae");
        const missing = layers.some(layer => layer.weight && !items.has(layer.key));
        const mode = count > 1 ? "画风融合" : count === 1 ? "单画风" : "原模型直通";
        find("[data-mode]").textContent = !hasModel ? (count ? mode : "选择画风") :
            bypass ? "原模型直通" : !character ? mode :
            count > 1 ? "角色＋画风融合" : count === 1 ? "角色＋画风" : "纯角色参考";
        find("[data-count]").textContent = count + " / 8";
        find("[data-count]").title = "启用的画风数量。角色与画风合计最多 8 张。";
        find("[data-add]").disabled = layers.length >= 8;
        find("[data-toggle]").disabled = !layers.length;
        find("[data-toggle]").textContent = original ? "原图 ⇄" : "效果 ⇄";
        const overflow = useRefs && character && count >= 8;
        status.classList.toggle("sd-warn", missing || overflow || needsClip || needsVae);
        status.textContent = missing ? "有源图不可用，请更换或移除对应画风" :
            overflow ? "角色与画风合计最多 8 张，请关闭部分画风" :
            !hasModel ? "可直接输出原图和名称。要应用参考，请接入底模与 VAE。" :
            needsVae ? "请连接与底模匹配的 VAE。" :
            needsClip ? "Anima 需要接入 CLIP，角色与画风合计最多 8 张。" :
            bypass ? "未应用参考，MODEL 输出原模型。" :
            !count ? "仅使用角色图。添加画风即可同时控制画风。" :
            count === 1 ? "IMAGE 输出画风原图。添加第二张即可融合。" :
            "权重独立生效。IMAGE 输出第一张启用的画风原图。";
    }

    function save() {
        const next = JSON.stringify(layers);
        if (next === recipe.value) return;
        node.graph?.beforeChange?.();
        recipe.value = next;
        recipe.callback?.(next);
        node.graph?.afterChange?.();
        node.setDirtyCanvas(true, true);
    }

    async function refresh() {
        const id = ++version;
        const spaces = [...new Set(layers.map(l => l.key.split(":")[0]))];
        items.clear();
        if (spaces.length) status.textContent = "正在读取源画风…";
        const results = await Promise.allSettled(spaces.map(readLibrary));
        if (id !== version) return;
        for (const result of results) if (result.status === "fulfilled") remember(result.value);
        render();
        const error = results.find(r => r.status === "rejected");
        if (error) status.textContent = error.reason.message;
    }

    function selection(layer) {
        const space = layer.key.split(":")[0];
        const catalog = [...items.values()].filter(i => i.key.startsWith(space + ":"));
        if (browse?.space === space) {
            const list = filtered(catalog, browse.filter, browse.text);
            if (list.some(i => i.key === layer.key)) return { ...browse, list };
        }
        const filter = items.get(layer.key)?.rating === "reject" ? "reject" : "all";
        return { space, filter, text: "", list: filtered(catalog, filter, "") };
    }

    function pick(index, recipes = false) {
        const current = layers[index];
        const { space, filter, text } = current ? selection(current) : { space: family(), filter: "all", text: "" };
        gallery({ space, filter: recipes ? "recipes" : filter, text, original: recipes ? false : original,
            key: current?.key }, result => {
            const selected = result.selected;
            if (recipes) {
                layers = selected.layers.map(({ key, weight }) => ({ key, weight }));
                browse = null;
                original = true;
                save();
                refresh();
            } else {
                browse = { space: result.space, filter: result.filter, text: result.text };
                original = result.original;
                remember(result.items);
                const layer = { key: selected.key, weight: current ? current.weight : selected.recommended ?? 1 };
                if (current) layers[index] = layer;
                else layers.push(layer);
                save();
                render();
                if (!current) grid.lastElementChild?.scrollIntoView({ block: "nearest" });
            }
        });
    }

    function singleControls(el, layer, item) {
        const { list, filter, text } = selection(layer);
        const at = list.findIndex(i => i.key === layer.key);
        const bar = element("div", "sd-cycle");
        const change = el.querySelector(".sd-change");
        change.replaceWith(bar);
        function control(label, title, offset) {
            const button = element("button", "", label);
            button.title = title;
            button.disabled = at < 0 || list.length < 2;
            button.onclick = () => {
                const step = offset || 1 + Math.floor(Math.random() * (list.length - 1));
                layer.key = list[(at + step + list.length) % list.length].key;
                save();
                render();
            };
            return button;
        }
        bar.append(control("‹", "上一张画风", -1), change, control("›", "下一张画风", 1),
            control("随机", "从筛选结果随机切换一次", 0));
        const badge = el.querySelector(".sd-layer-top > span");
        if (at >= 0) {
            const group = text ? "搜索" : filter === "blend" ? "融合" : ratings[filter];
            badge.textContent += "  ·  " + (group || "") + " " + (at + 1) + "/" + list.length;
        }
        if (item?.recommended != null) {
            const apply = element("button", "sd-recommend", "推荐 " + item.recommended);
            apply.title = "应用画风卡推荐权重";
            apply.onclick = () => {
                layer.weight = item.recommended;
                save();
                render();
            };
            el.querySelector(".sd-weight").append(apply);
        }
    }

    function card(layer, i) {
        const item = items.get(layer.key);
        const [space, id] = layer.key.split(":");
        const el = element("div", "sd-layer");
        el.innerHTML = `
            <div class="sd-layer-top">
                <button class="sd-layer-photo" title="点击放大"></button>
                <span></span><button data-remove title="移除此画风" aria-label="移除此画风">×</button>
            </div>
            <button class="sd-change" title="更换画风"><span class="sd-name"></span><span>更换</span></button>
            <div class="sd-weight">
                <input type="range" min="0" max="2" step="0.01" aria-label="权重滑块">
                <input type="number" min="0" max="2" step="0.01" aria-label="画风权重">
            </div>`;
        const get = s => el.querySelector(s);
        const photo = get(".sd-layer-photo");
        const view = item && preview(item, original);
        if (item) {
            photo.append(image(item, view));
            photo.onclick = () => zoom(item, view);
        } else {
            photo.textContent = "源图不可用 · 点击更换";
            photo.onclick = () => pick(i);
        }
        get(".sd-layer-top > span").textContent = names[space] + " · #" + id;
        const title = get(".sd-name");
        title.textContent = item?.name || "重新选择";
        title.title = title.textContent;
        get(".sd-change").onclick = () => pick(i);
        get("[data-remove]").onclick = () => {
            layers.splice(i, 1);
            save();
            render();
        };
        const slider = get("input[type=range]"), number = get("input[type=number]");
        function sync(weight) {
            slider.value = weight;
            number.value = weight;
            el.classList.toggle("sd-off", weight === 0);
            slider.style.setProperty("--amount", (weight * 50) + "%");
        }
        sync(layer.weight);
        slider.oninput = () => sync(slider.valueAsNumber);
        slider.onchange = () => {
            layer.weight = slider.valueAsNumber;
            save();
            describe();
        };
        number.onkeydown = e => {
            e.stopPropagation();
            if (e.key === "Enter") number.blur();
            if (e.key === "Escape") { sync(layer.weight); number.blur(); }
        };
        number.onchange = () => {
            const value = number.valueAsNumber;
            if (Number.isFinite(value)) layer.weight = Math.min(2, Math.max(0, value));
            sync(layer.weight);
            save();
            describe();
        };
        if (layers.length === 1) singleControls(el, layer, item);
        return el;
    }

    function render() {
        const top = grid.scrollTop;
        grid.replaceChildren(...layers.map(card));
        if (!layers.length) {
            const empty = element("button", "sd-add-first", "＋  从画风库选择第一张参考图");
            empty.onclick = () => pick();
            grid.append(empty);
        }
        grid.scrollTop = top;
        describe();
    }

    find("[data-add]").onclick = () => pick();
    find("[data-load]").onclick = () => pick(undefined, true);
    find("[data-refresh]").onclick = refresh;
    find("[data-toggle]").onclick = () => { original = !original; render(); };
    panel.addEventListener("pointerdown", e => e.stopPropagation());
    panel.addEventListener("wheel", e => {
        if (grid.contains(e.target) && grid.scrollHeight > grid.clientHeight) e.stopPropagation();
    }, { passive: true });

    node.sdRestore = () => {
        browse = null;
        try {
            const data = JSON.parse(recipe.value || "[]");
            if (!Array.isArray(data) || data.length > 8 || !data.every(l =>
                /^(anima|moss):[0-9]+:[0-9a-f]{16}$/.test(l?.key) &&
                Number.isFinite(l.weight) && l.weight >= 0 && l.weight <= 2)) throw Error();
            layers = data;
            refresh();
        } catch {
            version++;
            layers = [];
            render();
            status.textContent = "配方格式错误，请重新选择画风";
        }
    };
    const connections = node.onConnectionsChange;
    node.onConnectionsChange = function () {
        const result = connections?.apply(this, arguments);
        queueMicrotask(describe);
        return result;
    };
    for (const widget of node.widgets.filter(w => ["adapter", "strength", "character_strength"].includes(w.name))) {
        const callback = widget.callback;
        widget.callback = function () {
            const result = callback?.apply(this, arguments);
            describe();
            return result;
        };
    }
    const dom = node.addDOMWidget("mixer_preview", "SD_MIXER", panel, {
        serialize: false, hideOnZoom: false, getMinHeight: () => 355,
    });
    dom.computeLayoutSize = () => ({ minHeight: 355, minWidth: 400 });
    node.setSize([Math.max(490, node.size[0]), Math.max(660, node.computeSize()[1])]);
    render();
}

app.registerExtension({
    name: "StyleDiscovery.Loader",
    beforeRegisterNodeDef(nodeType, data) {
        if (data.name !== "StyleDiscoveryLoader" && data.name !== "StyleDiscoveryMixer") return;
        const proto = nodeType.prototype;
        const created = proto.onNodeCreated, configured = proto.onConfigure;
        proto.onNodeCreated = function () {
            const result = created?.apply(this, arguments);
            if (data.name === "StyleDiscoveryMixer") setupMixer(this);
            else setupNode(this);
            return result;
        };
        proto.onConfigure = function () {
            const result = configured?.apply(this, arguments);
            queueMicrotask(() => this.sdRestore?.());
            return result;
        };
    },
});

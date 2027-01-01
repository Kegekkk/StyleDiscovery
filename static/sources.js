'use strict';

(() => {
  const dialog = $('sources'), trigger = $('sourcesBtn');
  trigger.innerHTML = `${icon('folder')}<span>素材采集</span>`;
  trigger.title = '素材采集';
  trigger.setAttribute('aria-label','素材采集');
  trigger.setAttribute('aria-haspopup','dialog');
  dialog.setAttribute('aria-labelledby','sourceTitle');
  dialog.innerHTML = `
    <div class="row title">
      <h2 id="sourceTitle">${icon('folder')}素材采集</h2>
      <span class="spacer"></span>
      <span id="sourcePlan"></span>
      <button class="iconBtn" id="sourceClose" aria-label="关闭采集面板">${icon('close')}</button>
    </div>
    <nav aria-label="采集面板">
      <button id="sourceSettings" aria-pressed="true" aria-controls="sourceForm">来源与规则</button>
      <button id="sourceHistory" aria-pressed="false" aria-controls="sourceReports">采集记录 <b id="reportCount">0</b></button>
      <span class="spacer"></span>
      <small id="sourceProgress" role="status"></small>
    </nav>
    <div class="row sourceLive" hidden>
      <div><span id="sourceLiveStats" role="status"></span><small id="sourceLiveName"></small></div>
      <button id="sourceStop">停止扫描</button>
    </div>
    <form id="sourceForm" autocomplete="off">
      <div class="sourceSelector">
        <label><input type="radio" name="kind" value="pixiv">Pixiv 排行榜</label>
        <label><input type="radio" name="kind" value="search">Pixiv 关键词</label>
        <label><input type="radio" name="kind" value="folder">本地文件夹</label>
      </div>
      <fieldset id="sourcePixiv">
        <div class="sourceRanking">
          <label id="rankKind">榜单<select name="ranking">
            <option value="daily">日榜</option><option value="weekly">周榜</option>
            <option value="monthly">月榜</option><option value="rookie">新人榜</option>
            <option value="original">原创榜</option>
          </select></label>
          <label id="rankDate">榜单日期 <small>留空取最新</small><input type="date" name="date"></label>
          <label id="searchWord">关键词<input name="keyword" type="text" maxlength="100" required placeholder="例如 風景" spellcheck="false"></label>
          <label id="searchMatch">匹配方式<select name="match">
            <option value="tag">标签包含</option><option value="exact">标签完全匹配</option>
            <option value="text">标题与说明</option>
          </select></label>
          <label>读取前几页<input type="number" min="1" max="10" name="pages" required></label>
        </div>
        <small><span id="pixivOrder"></span>仅采集公开全年龄插画的首图。预扫描仅读取列表，相似度和文件完整性在入库时检查。请遵守平台规则与创作者许可。</small>
      </fieldset>
      <fieldset id="sourceFolder">
        <label>本地绝对路径<input type="text" name="folder" spellcheck="false" placeholder="留空使用 ${moss?'data/moss/inbox':'data/inbox'}"></label>
        <div class="row">
          <label class="check"><input type="checkbox" name="recursive">包含子文件夹</label>
          <small>可选用 gallery-dl 的 Pixiv JSON 文件读取画师与标签。</small>
        </div>
      </fieldset>
      <div class="sourceColumns">
        <section>
          <h3>${icon('tune')}筛选规则</h3>
          <div class="sourceLimits">
            <label>单次入库上限<input type="number" name="limit" min="1" max="500" required></label>
            <label>每位画师上限 <small>0 不限</small><input type="number" name="per_artist" min="0" max="500" required></label>
            <label>最短边下限 <small>像素</small><input type="number" name="min_side" min="0" max="10000" required></label>
            <label>长短边比上限<input type="number" name="max_ratio" min="1" max="100" step="any" required></label>
          </div>
          <label>排除标签 <small>用逗号分隔</small><input type="text" name="exclude_tags" placeholder="例如 manga, comic" spellcheck="false"></label>
          <label class="sourceSimilarity">相似图去重
            <select name="similarity">
              <option value="-1">关闭</option><option value="0">仅相同指纹</option>
              ${Array.from({length:12},(_,i)=>`<option value="${i+1}">${i+1}${i===3?' · 推荐':''}</option>`).join('')}
            </select>
          </label>
          <small>数值越大，跳过的近似图越多。完全相同的文件始终去重。</small>
        </section>
        <section>
          <h3>${icon('pending')}定时与生成</h3>
          <label class="check"><input type="checkbox" name="enabled">每天自动采集</label>
          <label class="sourceTime">本机时间<input type="time" name="time" required></label>
          <small>保存后从下次到点开始，选片台服务需保持运行。错过时当天补跑。</small>
          <label class="check"><input type="checkbox" name="generate">入库后自动生成</label>
          <small>手动和定时入库都使用已保存的默认参数。预扫描不入库、不生成。</small>
          <div id="sourceDefaults"></div>
        </section>
      </div>
    </form>
    <div id="sourceReports" hidden></div>
    <div class="row sourceFooter">
      <button id="sourceReset" class="textBtn">恢复已保存</button>
      <button id="sourceSave">保存设置</button>
      <button id="sourceBack" hidden>返回设置</button>
      <span class="spacer"></span>
      <button id="sourcePreview">预扫描</button>
      <button id="sourceRun" class="primary">立即入库</button>
    </div>`;

  const form = $('sourceForm'), fields = form.elements;
  const numberFields = ['pages','limit','per_artist','min_side','max_ratio','similarity'];
  const textFields = ['kind','ranking','date','keyword','match','folder','time','exclude_tags'];
  const toggles = ['recursive','enabled','generate'];
  let dirty = false, submitting = false, records = false, lastReport = null;

  function setForm(data) {
    for (const key of [...textFields,...numberFields]) fields[key].value = data[key] ?? (key==='match'?'tag':'');
    for (const key of toggles) fields[key].checked = data[key];
    dirty = false;
    syncControls();
  }

  function sourceData() {
    const data = {};
    for (const key of numberFields) data[key] = Number(fields[key].value);
    for (const key of textFields) data[key] = fields[key].value.trim();
    for (const key of toggles) data[key] = fields[key].checked;
    if (!data.enabled && !data.time) data.time = state.source.time;
    if (data.kind==='folder') data.pages = state.source.pages;
    data.exclude_tags = data.exclude_tags.replaceAll('，',',');
    return data;
  }

  function syncControls() {
    const pixiv = fields.kind.value !== 'folder', search = fields.kind.value === 'search';
    $('rankKind').hidden = $('rankDate').hidden = fields.ranking.disabled = fields.date.disabled = search;
    $('searchWord').hidden = $('searchMatch').hidden = fields.keyword.disabled = fields.match.disabled = !search;
    fields.keyword.setCustomValidity(search && !fields.keyword.value.trim()?'请输入检索关键词':'');
    $('pixivOrder').textContent = search?'按最新发布顺序检索。':'按榜单排名读取。';
    $('sourcePixiv').hidden = $('sourcePixiv').disabled = !pixiv;
    $('sourceFolder').hidden = $('sourceFolder').disabled = pixiv;
    fields.time.disabled = !fields.enabled.checked;
    $('sourceDefaults').hidden = !fields.generate.checked;
    $('sourceReset').hidden = $('sourceSave').hidden = records;
    $('sourceReset').disabled = $('sourceSave').disabled = submitting || !dirty;
    $('sourceBack').hidden = !records;
    $('sourcePreview').disabled = $('sourceRun').disabled = submitting || state.scanning;
    $('sourceRun').textContent = fields.generate.checked?'入库并生成':'立即入库';
    $('sourceProgress').textContent = state.scanning ? '扫描中…' : submitting ? '提交中…' : dirty ? '使用未保存设置' : '';
  }

  function showRecords(value) {
    records = value;
    $('sourceSettings').setAttribute('aria-pressed',!value);
    $('sourceHistory').setAttribute('aria-pressed',value);
    form.hidden = value;
    $('sourceReports').hidden = !value;
    syncControls();
  }

  function reportHTML(r, index) {
    const preview = r.mode === 'preview';
    const mode = preview?'预扫描':r.mode==='daily'?'定时采集':'手动采集';
    const stamp = new Date(r.created).toLocaleString('zh-CN',{hour12:false});
    const rows = r.rows.map(row => {
      const name = escapeHTML(row.name);
      const link = /^https:\/\/(?:www\.)?pixiv\.net\/(?:[a-z-]+\/)?artworks\/\d+\/?$/i.test(row.url)
        ? `<a target="_blank" rel="noopener noreferrer" href="${escapeHTML(row.url)}">${name} ${icon('external')}</a>` : name;
      return `<li><span>${link}</span><small class="${row.accepted?'accepted':''}">${escapeHTML(row.reason || (row.accepted?(preview?'候选':'已入库'):'跳过'))}</small></li>`;
    }).join('');
    return `<details ${index===0?'open':''}>
      <summary><b>${mode}</b> <small>${escapeHTML(stamp)}</small>
        <span class="sourceCounts">${preview?'候选':'入库'} ${r.added} · 跳过 ${r.skipped}${preview?'':' · 排队 '+r.queued}${r.errors?' · 错误 '+r.errors:''}</span>
      </summary>
      <div class="sourceReport">
        <p>${escapeHTML(r.folder)}</p>
        ${r.error?`<p class="error">${escapeHTML(r.error)}</p>`:''}
        ${rows?`<ul>${rows}</ul>`:''}
        ${r.added+r.skipped+r.errors>r.rows.length?`<small>仅显示 ${r.rows.length} 条明细，已保留所有入选项。</small>`:''}
      </div>
    </details>`;
  }

  function update() {
    if (!state?.source) return;
    trigger.classList.toggle('scanning', !!state.scanning);
    if (!dialog.open) return;
    if (!dirty) setForm(state.source);
    const d = state.defaults;
    const character = roleLabel(refsOf(d));
    $('sourceDefaults').textContent = `${character} · 种子 ${d.seed} · 画风强度 ${d.strength}`;
    $('sourceDefaults').title = d.positive;
    $('sourcePlan').textContent = state.source.enabled ? '每天 '+state.source.time : '定时已关闭';
    $('sourcePlan').classList.toggle('enabled',state.source.enabled);
    const live = state.progress;
    $('sourceStop').parentElement.hidden = !state.scanning;
    $('sourceStop').disabled = !!live?.stopping;
    $('sourceStop').textContent = live?.stopping ? '正在停止…' : '停止扫描';
    $('sourceLiveStats').textContent = live
      ? `选中 ${live.added} · 跳过 ${live.skipped} · 排队 ${live.queued} · 错误 ${live.errors}`
      : '正在准备扫描…';
    $('sourceLiveName').textContent = live?.name || '';
    const reports = state.reports;
    const latest = reports[0]?.id ?? 0;
    if (lastReport !== latest) {
      $('reportCount').textContent = reports.length;
      $('sourceReports').innerHTML = reports.map(reportHTML).join('') ||
        '<p class="sourceEmpty">暂无采集记录。可先预扫描，检查候选作品与跳过原因。</p>';
      $('sourceReports').scrollTop = 0;
      lastReport = latest;
    }
    syncControls();
  }

  async function submit(action) {
    if (submitting) return;
    if (!form.checkValidity()) {
      showRecords(false);
      form.reportValidity();
      return;
    }
    const source = sourceData();
    submitting = true;
    syncControls();
    try {
      if (action === 'save') {
        if (await post('source',source)) {
          if (JSON.stringify(sourceData()) === JSON.stringify(source)) dirty = false;
          toast('采集设置已保存');
        }
      } else if (await post('scan',{preview:action==='preview',source})) {
        showRecords(true);
      }
    } finally {
      submitting = false;
      syncControls();
    }
  }

  trigger.onclick = () => {
    if (!state?.source) return toast('采集设置尚未加载，请检查选片台服务。',true);
    dialog.showModal();
    update();
    showRecords(!!state.scanning);
  };
  $('sourceClose').onclick = () => dialog.close();
  $('sourceSettings').onclick = $('sourceBack').onclick = () => showRecords(false);
  $('sourceHistory').onclick = () => showRecords(true);
  $('sourceReset').onclick = () => setForm(state.source);
  $('sourceSave').onclick = () => submit('save');
  $('sourcePreview').onclick = () => submit('preview');
  $('sourceStop').onclick = async () => {
    $('sourceStop').disabled = true;
    if (!await post('scan/stop',{})) $('sourceStop').disabled = false;
  };
  $('sourceRun').onclick = () => submit('run');
  form.oninput = () => { dirty = true; syncControls(); };
  form.onsubmit = e => e.preventDefault();
  window.addEventListener('style:state',update);
})();

'use strict';

// Only the small live panel needs updating on each progress poll.
const phases = {preparing:'准备参考图',waiting:'等待 ComfyUI 调度',running:'ComfyUI 执行中',
  encoding:'编码提示词',reference:'处理参考图',sampling:'采样中',decoding:'解码图像',saving:'保存结果'};
let liveJobs = [], pastJobs = [], recentLimit = 8, typicalSeconds = null;
let recentMarkup = '';

function duration(seconds) {
  const s = Math.max(1,Math.round(seconds));
  if (s<60) return s+' 秒';
  if (s<3600) return Math.floor(s/60)+' 分'+(s%60?' '+s%60+' 秒':'');
  return Math.floor(s/3600)+' 小时 '+Math.floor(s%3600/60)+' 分';
}

function paintProgress() {
  const active = liveJobs.find(j=>j.run.status==='running');
  const live = state.execution;
  $('qLive').hidden = !active;
  if (!active) return;
  const info = live?.id===active.run.id ? live : {};
  const sampling = info.stage==='sampling' && info.steps && info.step;
  const bar = $('qProgress');
  $('qStage').textContent = !state.online ? '等待重新连接' : sampling ?
    '采样 '+info.step+' / '+info.steps+' 步' : phases[info.stage] || '准备任务';
  $('qTime').textContent = info.elapsed==null ? '' : '已用 '+duration(info.elapsed);
  bar.hidden = !sampling || !state.online;
  if (sampling) {
    bar.max = info.steps;
    bar.value = info.step;
  }
  const hints = [];
  if (state.online && info.elapsed!=null) {
    const remaining = typicalSeconds - info.elapsed;
    if (sampling && info.sample_remaining>0) hints.push('采样还需约 '+duration(info.sample_remaining));
    else if (remaining>0) hints.push('本张还需约 '+duration(remaining));
    else if (!typicalSeconds && !['decoding','saving'].includes(info.stage)) hints.push('正在收集耗时数据');
    if (!state.paused && liveJobs.length>1 && typicalSeconds) {
      hints.push('后续 '+(liveJobs.length-1)+' 张约需 '+duration(typicalSeconds*(liveJobs.length-1)));
    }
  }
  $('qEstimate').textContent = hints.join(' · ');
  $('qEstimate').hidden = !hints.length;
}

function jobRow({item,run}) {
  const done = run.status==='done', failed = run.status==='failed';
  const metadata = ['#'+run.id,runName(run),runKind(run)];
  if (done && run.elapsed) metadata.push('用时 '+duration(run.elapsed));
  const label = escapeHTML(item.name);
  const action = done ? '<button class="textBtn" data-result="'+run.id+'">查看结果</button>' :
    run.status==='queued' ? '<button class="textBtn" data-cancel="'+run.id+'">取消</button>' : '';
  return '<div class="job"><div class="row"><img loading="lazy" alt="" src="'+escapeHTML(done?run.thumb:item.thumb)+'">'+
    '<span class="name" title="'+label+'">'+label+'<small>'+escapeHTML(metadata.filter(Boolean).join(' · '))+'</small></span>'+
    '<small class="'+(failed?'error':'')+'">'+statuses[run.status]+'</small>'+action+'</div>'+
    (failed?'<details><summary>查看失败原因</summary>'+escapeHTML(run.error||'未返回错误详情')+'</details>':'')+'</div>';
}

function renderRecent() {
  $('qHistory').hidden = !pastJobs.length;
  const html = pastJobs.slice(0,recentLimit).map(jobRow).join('');
  if (recentMarkup!==html) {
    recentMarkup = html;
    $('recentJobs').innerHTML = html;
  }
  $('moreJobs').hidden = pastJobs.length<=recentLimit;
}

function updateQueue() {
  const open = $('queue').open;
  liveJobs = [];
  pastJobs = [];
  for (const item of state.items) {
    for (const run of item.runs) {
      if (busy(run)) liveJobs.push({item,run});
      else if (open) pastJobs.push({item,run});
    }
  }
  $('qCount').textContent = (state.paused?'暂停 · ':'')+liveJobs.length+(state.other_jobs?' + '+state.other_jobs:'');
  if (!open) return;
  liveJobs.sort((a,b)=>a.run.id-b.run.id);
  pastJobs.sort((a,b)=>b.run.id-a.run.id);
  const last = pastJobs.find(j=>j.run.status==='done');
  $('lastResult').hidden = !last;
  if (last) {
    $('lastResult').dataset.result = last.run.id;
    $('lastResult').title = last.item.name+' · #'+last.run.id;
  }
  // Ignore instant cache hits. Keep Anima and Moss estimates independent.
  const times = pastJobs.filter(j=>j.run.status==='done' && j.run.elapsed>=3)
    .slice(0,12).map(j=>j.run.elapsed).sort((a,b)=>a-b);
  const mid = Math.floor(times.length/2);
  typicalSeconds = !times.length ? null : times.length%2 ? times[mid] : (times[mid-1]+times[mid])/2;
  $('pause').textContent = state.paused?'恢复队列':'暂停队列';
  const running = liveJobs.filter(j=>j.run.status==='running').length;
  const summary = [workspaceName, running+' 个运行', (liveJobs.length-running)+' 个等待'];
  if (state.paused) summary.push('已暂停后续提交');
  if (!state.online) summary.push('等待 ComfyUI 连接');
  if (state.other_jobs) summary.push(otherName+' 库另有 '+state.other_jobs+' 个任务');
  $('qSummary').textContent = summary.join(' · ');
  paintProgress();
  $('jobs').innerHTML = liveJobs.map(jobRow).join('') || '<p>当前没有排队或运行的任务</p>';
  renderRecent();
}

$('queueBtn').onclick = ()=>{
  if (!state) return;
  recentLimit = 8;
  $('queue').showModal();
  updateQueue();
  $('queue').querySelector('.queueBody').scrollTop = 0;
};
$('jobs').onclick = e=>{
  if (e.target.dataset.cancel) post('cancel',{ids:[+e.target.dataset.cancel]});
};
$('pause').onclick = ()=>post('pause',{paused:!state.paused});
$('moreJobs').onclick = ()=>{recentLimit+=16;renderRecent();};
$('lastResult').onclick = $('recentJobs').onclick = e=>{
  const id = Number(e.target.dataset.result);
  const job = pastJobs.find(j=>j.run.id===id && j.run.status==='done');
  if (!job) return;
  $('queue').close();
  if (onCharacters()) {
    pickerTarget='defaults';
    history.replaceState(null,'',location.pathname+location.search);
    switchPage();
  }
  openDetail(job.item.id,id);
};

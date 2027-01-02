const percent = metric => metric?.value == null
  ? '暂无数据'
  : `${(metric.value * 100).toFixed(1)}%（${metric.numerator}/${metric.denominator}）`;

const failureLabels = {
  invalid_input: '输入无效', unavailable: '目标不可用', conflict: '版本或操作冲突',
  capacity: '容量限制', maintenance: '维护中', dependency: '依赖不可用',
  integrity: '完整性检查失败', internal: '内部错误', tool_error: '其他工具错误',
};

export function renderOperations({data, card, element}) {
  if (!data) return;
  const panel = card('Agent、技能与 MCP 运营统计');
  panel.classList.add('operations-observability');
  panel.setAttribute('aria-label', 'Agent、技能与 MCP 运营统计');
  const grid = element('div', undefined, 'operations-grid');
  panel.append(grid);
  const section = title => {
    const box = element('section');
    box.append(element('h3', title));
    grid.append(box);
    return box;
  };
  const line = (box, label, value) => {
    const row = element('div', undefined, 'operations-row');
    row.append(element('dt', label), element('dd', String(value)));
    box.append(row);
  };
  const metrics = (box, rows) => {
    const list = element('dl');
    for (const [label, value] of rows) line(list, label, value);
    box.append(list);
  };
  const note = (box, text) => box.append(element('p', text));
  const details = (box, title, items) => {
    if (!items.length) return;
    const disclosure = element('details');
    const list = element('ul');
    for (const item of items) list.append(element('li', item));
    disclosure.append(element('summary', title), list);
    box.append(disclosure);
  };
  const empty = (box, key) => note(box, data.unavailable.includes(key)
    ? '数据超过读取上限，请缩短时间范围。' : '所选范围暂无数据。');
  const latency = value => value.samples
    ? `P50 ${value.p50_ms} ms · P95 ${value.p95_ms} ms（${value.samples} 次）` : '暂无数据';

  const native = section('Agent 原生 MCP 使用');
  if (data.native_mcp) {
    const row = data.native_mcp;
    metrics(native, [['观测调用', row.calls], ['调用主体', row.actors], ['未归属实例', row.unattributed_calls],
      ['错误率', percent(row.error_rate)], ['调用耗时', latency(row.latency)]]);
    details(native, `工具调用（${row.tools.length}/${row.tool_count}）`,
      row.tools.map(item => `${item.tool} · ${item.calls} 次`));
  } else empty(native, 'native_mcp');

  const gateway = section('MCP 网关回执');
  if (data.gateway_mcp) {
    const row = data.gateway_mcp;
    metrics(gateway, [['请求 / 已发出', `${row.requests} / ${row.issued}`],
      ['成功 / 工具错误', `${row.successes} / ${row.tool_errors}`],
      ['待定 / 未知', `${row.pending} / ${row.unknown}`], ['未发出 / 已取消', `${row.not_sent} / ${row.cancelled}`],
      ['已确认结果错误率', percent(row.error_rate)], ['发出到回执耗时', latency(row.latency)]]);
  } else empty(gateway, 'gateway_mcp');

  const contributions = section('Agent 贡献');
  if (data.contributions) {
    const row = data.contributions;
    metrics(contributions, [['保存的记忆源版本', row.memory_saved ?? '暂无数据'],
      ['更新的记忆源版本', row.memory_updated ?? '暂无数据'], ['技能发布', row.skill_releases],
      ['技能提案', row.skill_proposals], ['技能反馈', row.skill_feedback]]);
  } else empty(contributions, 'contributions');

  const skills = section('技能加载与执行结果');
  if (data.skills) {
    const {deliveries, reported_outcomes: outcomes, versions, version_count: count} = data.skills;
    metrics(skills, [['交付技能说明', deliveries?.instructions ?? '暂无数据'],
      ['交付附件', deliveries?.attachments ?? '暂无数据'],
      ['上报成功 / 失败 / 未知', outcomes ? `${outcomes.succeeded} / ${outcomes.failed} / ${outcomes.unknown}` : '暂无数据']]);
    note(skills, '加载统计采用服务端文件交付记录。执行结果由调用方独立上报。');
    if (data.unavailable.includes('native_mcp')) note(skills, '文件交付超过读取上限。');
    details(skills, `技能版本（${versions.length}/${count}）`, versions.map(item =>
      `${item.name} v${item.revision} · 说明 ${item.instructions ?? '暂无数据'} · 附件 ${item.attachments ?? '暂无数据'} · 结果上报 ${item.reports ?? '暂无数据'}`));
  } else empty(skills, 'skills');

  const experience = section('经验候选与复发率');
  if (data.experience) {
    const row = data.experience;
    metrics(experience, [['经验候选', row.candidate_count], ['观测错误复发率', percent(row.recurrence_rate)]]);
    note(experience, '按工具和错误类别分组。每组第二次及以后出现的错误计为复发。');
    details(experience, `重复错误（${row.candidates.length}/${row.candidate_count}）`, row.candidates.map(item =>
      `${item.tool} · ${failureLabels[item.failure_class] || '工具错误'} · ${item.occurrences} 次`));
  } else empty(experience, 'native_mcp');
}

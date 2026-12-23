/* ===================================================================
 * 招聘知识诊断系统 —— 静态演示数据层 + 浏览器本地 GraphRAG 引擎
 * 1) 从完整图谱快照构建检索索引与职位目录
 * 2) 覆盖 window.fetch，把 /api/* 映射到快照数据
 * 3) 非内置问题在浏览器内完成实体链接、关系检索、答案拼装与引用校验
 * =================================================================== */
(function () {
  const D = window.DEMO_DATA;
  const IDX = D.entity_index;
  const NODES = IDX.nodes, ADJ = IDX.adj, DETAILS = IDX.details, LIST = IDX.list;
  const MAX_SUBGRAPH = 60;

  function full(n) {
    return Object.assign({ aliases: [], props: {}, degree: 0, confidence: 1.0 }, n);
  }
  function ok(data) {
    return { ok: true, status: 200, json: async () => data, text: async () => JSON.stringify(data) };
  }
  function bad(status, detail) {
    return { ok: false, status, json: async () => ({ detail }), text: async () => JSON.stringify({ detail }) };
  }

  // -------------------- 完整图谱轻量索引 --------------------
  const Q = window.DEMO_QA_DATA;
  const Q_NODES = [], Q_ADJ = [];
  function normText(text) {
    return (text || '').toLowerCase().replace(
      /[\s\u3000，。！？!?、；;：:“”"‘’'（）()\[\]【】]/g, '');
  }
  if (Q) {
    Q.entities.forEach((row, i) => {
      Q_NODES.push({ i, id: row[0], name: row[1], type: row[2], type_label: row[3],
        aliases: row[4] || [], props: row[5] || {}, sources: row[6] || [],
        norm: normText(row[1]) });
      Q_ADJ.push([]);
    });
    Q.relations.forEach(row => {
      const base = { type: Q.relation_types[row[2]],
        type_label: Q.relation_labels[Q.relation_types[row[2]]], weight: row[3] };
      Q_ADJ[row[0]].push(Object.assign({}, base, { other: row[1], direction: 'out' }));
      Q_ADJ[row[1]].push(Object.assign({}, base, { other: row[0], direction: 'in' }));
    });
  }
  window.GRAPH_INDEX = { nodes: Q_NODES, adj: Q_ADJ, raw: Q };

  // -------------------- 职位目录（供检索与诊断） --------------------
  function monthly(v, unit) {
    if (!v) return 0;
    const u = unit || '';
    if (u.indexOf('年') >= 0) return Math.round(v / 12);
    if (u.indexOf('天') >= 0) return Math.round(v * 21.75);
    if (u.indexOf('时') >= 0) return Math.round(v * 174);
    return Math.round(v);
  }
  const JOB_CATALOG = [];
  Q_NODES.forEach(n => {
    if (n.type !== 'Job') return;
    const rec = { id: n.id, name: n.name, city: n.props.city || '',
      experience: n.props.experience || '', keyword: n.props.keyword || '',
      description: n.props.description || '', skills: [], salaryText: '',
      salaryMin: 0, salaryMax: 0, salaryUnit: '', company: '', education: '',
      sources: n.sources || [] };
    Q_ADJ[n.i].forEach(r => {
      const o = Q_NODES[r.other];
      if (!o) return;
      if (r.type === 'REQUIRE') rec.skills.push(o.name);
      else if (r.type === 'OFFER' && !rec.salaryText) {
        rec.salaryText = o.name;
        rec.salaryUnit = o.props.unit || '';
        rec.salaryMin = monthly(Number(o.props.min), rec.salaryUnit);
        rec.salaryMax = monthly(Number(o.props.max), rec.salaryUnit);
      } else if (r.type === 'LOCATED' && !rec.city) rec.city = o.name;
      else if (r.type === 'PUBLISH' && !rec.company) rec.company = o.name;
      else if (r.type === 'NEED_EDU' && !rec.education) rec.education = o.name;
    });
    rec.skills = Array.from(new Set(rec.skills)).slice(0, 12);
    JOB_CATALOG.push(rec);
  });
  window.JOB_CATALOG = JOB_CATALOG;

  // -------------------- 意图与证据引擎 --------------------
  const INTENT_RULES = [
    ['salary', ['薪资', '月薪', '工资', '待遇', '薪水', '年薪', '多少钱', '收入', '薪酬']],
    ['skill', ['技能', '要求什么', '需要什么', '熟悉', '掌握', '会用', '技术栈', '能力要求', '门槛']],
    ['process', ['流程', '环节', '面试', '笔试', '步骤', '几轮', '入职', '背调', '面经']],
    ['company', ['企业', '公司', '哪家', '简介', '规模', '行业', '是谁', '介绍']],
    ['location', ['哪些城市', '在哪个城市', '工作地点', '地点', '哪里', '分布', '城市']],
    ['recommend', ['推荐', '适合', '匹配', '应该投', '能投', '求职建议', '投递', '投什么',
      '找什么工作', '做什么工作', '就业方向', '应该找']],
    ['stat', ['多少', '统计', '一共', '总共', '哪些', '分布', '平均', '整体', '概况']]
  ];
  const INTENT_LABELS = { salary: '薪资查询', skill: '技能要求', process: '招聘流程',
    company: '企业信息', location: '地区分布', recommend: '职位推荐', stat: '图谱统计',
    other: '通用问答' };
  const REL_ORDER = {
    salary: ['提供'], skill: ['要求', '具备'], process: ['遵循', '后继环节'],
    company: ['发布', '属于行业', '位于'], location: ['位于'],
    recommend: ['期望', '具备', '要求']
  };
  const INVERSE_LABELS = { '后继环节': '前驱环节', '发布': '发布方', '提供': '提供方',
    '要求': '要求方', '期望': '被期望', '具备': '被谁具备' };

  function detectIntent(question) {
    const scores = {};
    INTENT_RULES.forEach(([intent, words]) => {
      const score = words.filter(w => question.toLowerCase().indexOf(w.toLowerCase()) >= 0).length;
      if (score) scores[intent] = score;
    });
    const ranked = Object.entries(scores).sort((a, b) => b[1] - a[1]);
    const intent = ranked.length ? ranked[0][0] : 'other';
    return { intent, label: INTENT_LABELS[intent], confidence: ranked.length ? 0.67 : 0.55 };
  }

  function linkEntities(question, intent) {
    const q = normText(question);
    if (!q) return [];
    const priors = { salary: { Job: 0.08, Salary: 0.04 },
      skill: { Job: 0.06, Skill: 0.08 }, company: { Company: 0.08 },
      recommend: { Candidate: 0.08, Skill: 0.05, Job: 0.04 },
      process: { Process: 0.08, Job: 0.04 } };
    const out = [];
    const genericNames = new Set(['技术', '数据', '工作', '职位', '岗位', '招聘', '公司',
      '企业', '行业', '城市', '薪资', '技能', '流程']);
    Q_NODES.forEach(e => {
      if (genericNames.has(e.norm) && q !== e.norm) return;
      let lexical = 0;
      [e.name].concat(e.aliases).forEach(name => {
        const n = normText(name);
        if (n.length < 2) return;
        if (n === q) lexical = Math.max(lexical, 1);
        else if (q.indexOf(n) >= 0)
          lexical = Math.max(lexical, 0.60 + Math.min(0.35, n.length * 0.035));
        else if (q.length >= 2 && q.length <= 18 && n.indexOf(q) >= 0)
          lexical = Math.max(lexical, 0.55 + 0.30 * q.length / n.length);
      });
      if (!lexical) return;
      const prior = (priors[intent] || {})[e.type] || 0;
      const score = Math.min(1, lexical + prior + Math.min(0.05, Q_ADJ[e.i].length * 0.002));
      out.push(Object.assign({}, e, { lexical_score: Math.round(lexical * 1000) / 1000,
        link_score: Math.round(score * 1000) / 1000 }));
    });
    out.sort((a, b) => b.link_score - a.link_score || Q_ADJ[b.i].length - Q_ADJ[a.i].length ||
      a.name.length - b.name.length);
    return out.slice(0, 8);
  }

  function prepareEvidence(items) {
    return items.slice(0, 8).map((ev, i) => Object.assign({}, ev, {
      id: 'E' + (i + 1), rank: i + 1, channel: ev.channel || 'entity',
      final_score: Math.round((ev.relevance || 0.7) * 1000) / 1000,
      pagerank: 0, sources: ev.sources || []
    }));
  }

  function makeResult(question, intentInfo, entities, rawEvidence, answer, rejected, reason, t0) {
    const evidence = prepareEvidence(rawEvidence);
    const valid = new Set(evidence.map(ev => ev.id));
    const cited = Array.from(new Set((answer.match(/\[E\d+\]/g) || [])
      .map(id => id.slice(1, -1)).filter(id => valid.has(id)))).sort();
    const evText = evidence.map(ev => ev.text).join(' ');
    const numbers = (answer.replace(/\[E\d+\]/g, '').match(/\d+(?:\.\d+)?/g) || []);
    const unverified = numbers.filter(n => evText.indexOf(n) < 0).slice(0, 5);
    const topLink = entities.length ? entities[0].link_score : 0.6;
    const confidence = rejected ? 0 : Math.round(Math.min(0.97,
      0.45 + 0.30 * topLink + 0.15 * Math.min(1, evidence.length / 3) + 0.07) * 1000) / 1000;
    return {
      question, answer, rejected, reject_reason: rejected ? reason : null,
      intent: intentInfo.intent, intent_label: intentInfo.label,
      intent_confidence: intentInfo.confidence,
      entities: entities.slice(0, 6).map(e => ({ id: e.id, name: e.name, type: e.type,
        type_label: e.type_label, link_score: e.link_score })),
      evidence, citations: { cited, invalid: [],
        citation_rate: Math.round(cited.length / Math.max(1, evidence.length) * 1000) / 1000,
        hallucinated_citation: false },
      unverified_numbers: unverified, confidence,
      generator: rejected ? 'browser-graph-guard' : 'browser-graph-evidence-composer',
      latency_ms: Math.round((performance.now() - t0) * 10) / 10,
      log_id: 'browser_' + Date.now().toString(36), user_id: 'web_user',
      created_at: new Date().toISOString()
    };
  }

  function entityEvidence(ent, intent) {
    const order = REL_ORDER[intent] || [];
    let items = Q_ADJ[ent.i].map(r => {
      const other = Q_NODES[r.other];
      return { id: other.id, relation: r.type, relation_label: r.type_label,
        direction: r.direction, name: other.name, type: other.type,
        type_label: other.type_label, weight: r.weight };
    });
    items.sort((a, b) => {
      const ai = order.indexOf(a.relation_label), bi = order.indexOf(b.relation_label);
      return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi) || b.weight - a.weight;
    });
    if (order.length) items = items.filter(it => order.indexOf(it.relation_label) >= 0);
    const perRel = {};
    items = items.filter(it => {
      const key = it.relation_label + it.direction;
      perRel[key] = (perRel[key] || 0) + 1;
      return perRel[key] <= 4;
    }).slice(0, 10);
    if (!items.length) return null;
    const relName = it => it.direction === 'out' ? it.relation_label
      : (INVERSE_LABELS[it.relation_label] || it.relation_label);
    const bits = items.map(it => relName(it) + '：' + it.name);
    let text = ent.name + '（' + ent.type_label + '）';
    const props = [];
    [['city', '城市'], ['scale', '规模'], ['experience', '经验']].forEach(([key, label]) => {
      if (ent.props[key]) props.push(label + ent.props[key]);
    });
    if (ent.props.description) props.push(String(ent.props.description).slice(0, 80));
    if (props.length) text += ' 属性：' + props.join('，');
    text += '；直接关系：' + bits.join('，');
    return { channel_label: '实体详情', text, items, relevance: 0.65 + 0.25 * ent.link_score,
      focus: { id: ent.id, name: ent.name, type: ent.type, type_label: ent.type_label },
      sources: ent.sources };
  }

  function answerEntities(question, intentInfo, entities, t0) {
    const evidence = entities.slice(0, 2).map(e => entityEvidence(e, intentInfo.intent))
      .filter(Boolean);
    if (!evidence.length) return null;
    evidence.forEach((ev, i) => { ev.id = 'E' + (i + 1); });
    const order = REL_ORDER[intentInfo.intent] || [];
    const parts = [];
    evidence.forEach(ev => {
      const buckets = {};
      ev.items.forEach(it => {
        const label = it.direction === 'out' ? it.relation_label :
          (INVERSE_LABELS[it.relation_label] || '←' + it.relation_label);
        if (!buckets[label]) buckets[label] = [];
        if (buckets[label].indexOf(it.name) < 0) buckets[label].push(it.name);
      });
      Object.keys(buckets).sort((a, b) => {
        const ai = order.indexOf(a), bi = order.indexOf(b);
        return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi);
      }).forEach(label => {
        parts.push(ev.focus.name + '（' + ev.focus.type_label + '）' + label + '：' +
          buckets[label].slice(0, 6).join('、') + ' [' + ev.id + ']');
      });
    });
    if (!parts.length) return null;
    return makeResult(question, intentInfo, entities, evidence,
      '根据知识图谱检索到的证据：' + parts.slice(0, 6).join('；') + '。',
      false, '', t0);
  }

  function collectJobs(entities) {
    const found = new Map();
    const nameTerms = [];
    function add(job, score, term) {
      if (!job || job.type !== 'Job') return;
      if (!found.has(job.i)) found.set(job.i, { job, score: 0, terms: new Set() });
      const hit = found.get(job.i);
      hit.score += score;
      if (term) hit.terms.add(term);
    }
    entities.forEach(ent => {
      if ((ent.type === 'Skill' || ent.type === 'Industry') && ent.name.length >= 2)
        nameTerms.push(ent.name);
      if (ent.type === 'Job') add(ent, 1.0, ent.name);
      Q_ADJ[ent.i].forEach(r => {
        const other = Q_NODES[r.other];
        if (ent.type === 'Skill' && r.type === 'REQUIRE') add(other, 0.85 + ent.link_score, ent.name);
        if (ent.type === 'City' && r.type === 'LOCATED') add(other, 0.80 + ent.link_score, ent.name);
        if (ent.type === 'Company' && r.type === 'PUBLISH') add(other, 0.85 + ent.link_score, ent.name);
        if (ent.type === 'Industry' && r.type === 'BELONG' && other.type === 'Company') {
          Q_ADJ[other.i].forEach(cr => {
            if (cr.type === 'PUBLISH') add(Q_NODES[cr.other], 0.65 + ent.link_score, ent.name);
          });
        }
      });
    });
    const terms = nameTerms.map(normText).filter(Boolean);
    if (terms.length) Q_NODES.forEach(job => {
      if (job.type !== 'Job') return;
      terms.forEach(term => { if (job.norm.indexOf(term) >= 0) add(job, 0.72, job.name); });
    });
    return Array.from(found.values()).sort((a, b) => b.score - a.score ||
      Q_ADJ[b.job.i].length - Q_ADJ[a.job.i].length).slice(0, 5);
  }

  function jobEvidence(hit) {
    const job = hit.job;
    const terms = Array.from(hit.terms).map(normText);
    const rels = Q_ADJ[job.i].map(r => ({ r, other: Q_NODES[r.other] }));
    const skills = rels.filter(x => x.r.type === 'REQUIRE' && x.r.direction === 'out')
      .sort((a, b) => {
        const am = terms.some(t => a.other.norm.indexOf(t) >= 0) ? 1 : 0;
        const bm = terms.some(t => b.other.norm.indexOf(t) >= 0) ? 1 : 0;
        return bm - am || b.r.weight - a.r.weight;
      }).slice(0, 5).map(x => x.other.name);
    const first = (type, direction) => {
      const candidates = rels.filter(x => x.r.type === type &&
        (!direction || x.r.direction === direction));
      const relevant = candidates.find(x => terms.indexOf(x.other.norm) >= 0);
      const hitRel = relevant || candidates[0];
      return hitRel ? hitRel.other.name : '';
    };
    const salary = first('OFFER', 'out'), city = first('LOCATED', 'out');
    const company = first('PUBLISH', 'in'), education = first('NEED_EDU', 'out');
    const segments = ['职位：' + job.name];
    if (skills.length) segments.push('要求技能：' + skills.join('、'));
    if (salary) segments.push('薪资：' + salary);
    if (city) segments.push('工作地点：' + city);
    if (company) segments.push('发布企业：' + company);
    if (education) segments.push('学历要求：' + education);
    const details = [];
    if (skills.length) details.push('要求' + skills.slice(0, 3).join('、'));
    if (salary) details.push('薪资' + salary);
    if (city) details.push('工作地点' + city);
    return { evidence: { channel_label: '关联职位', text: segments.join('；'),
      relevance: Math.min(0.98, 0.65 + hit.score / 10), sources: job.sources },
      answer: job.name + (details.length ? '（' + details.join('，') + '）' : '') };
  }

  function answerJobs(question, intentInfo, entities, t0) {
    const candidate = entities.find(e => e.type === 'Candidate');
    if (candidate && D.recommend[candidate.id] && D.recommend[candidate.id].items.length) {
      const rec = D.recommend[candidate.id];
      const text = '为' + candidate.name + '推荐职位：' + rec.items.slice(0, 5).map((it, i) =>
        (i + 1) + '. ' + it.name + (it.company ? '（' + it.company + '）' : '') +
        (it.salary ? ' ' + it.salary : '')).join('；');
      const ev = { channel: 'recommend', channel_label: '混合推荐', text,
        relevance: 0.95, sources: candidate.sources };
      return makeResult(question, intentInfo, entities, [ev], text + ' [E1]。', false, '', t0);
    }
    const hits = collectJobs(entities);
    if (!hits.length) return null;
    const built = hits.map(jobEvidence);
    const evidence = built.map(x => x.evidence);
    evidence.forEach((ev, i) => { ev.id = 'E' + (i + 1); });
    const terms = Array.from(new Set(entities.filter(e => e.type !== 'Job')
      .map(e => e.name))).slice(0, 3);
    const lead = terms.length ? '根据问题中识别到的“' + terms.join('、') +
      '”，图谱中相关的职位包括：' : '根据图谱关系，匹配到的职位包括：';
    const answer = lead + built.map((x, i) => x.answer + ' [E' + (i + 1) + ']').join('；') + '。';
    return makeResult(question, intentInfo, entities, evidence, answer, false, '', t0);
  }

  function globalStats(question, intentInfo, t0) {
    const counts = {};
    Q_NODES.forEach(e => { counts[e.type_label] = (counts[e.type_label] || 0) + 1; });
    const text = '知识图谱当前共 ' + Q_NODES.length + ' 个实体、' + Q.relations.length +
      ' 条关系；实体类型分布：' + Object.entries(counts).map(x => x[0] + x[1] + '个').join('、') + '。';
    const ev = { channel: 'community', channel_label: '图谱统计', text, relevance: 0.98 };
    return makeResult(question, intentInfo, [], [ev], '图谱统计：' + text + ' [E1]', false, '', t0);
  }

  function genericProcess() {
    const next = {}, targets = new Set();
    Q_NODES.forEach(e => {
      if (e.type !== 'Process') return;
      Q_ADJ[e.i].forEach(r => {
        if (r.type === 'NEXT' && r.direction === 'out') {
          next[e.i] = r.other;
          targets.add(r.other);
        }
      });
    });
    let start = Q_NODES.find(e => e.type === 'Process' && next[e.i] !== undefined && !targets.has(e.i));
    if (!start) return null;
    const names = [], seen = new Set();
    let current = start.i;
    while (current !== undefined && !seen.has(current) && names.length < 12) {
      seen.add(current);
      names.push(Q_NODES[current].name);
      current = next[current];
    }
    if (names.length < 2) return null;
    return { channel: 'path', channel_label: '流程路径', text: '通用招聘流程：' + names.join(' → '),
      relevance: 0.94, sources: start.sources };
  }

  /* ---------------- 语义扩展兜底：实体未命中时也给出可溯源回答，不直接拒答 ---------------- */
  const MAJOR_SKILLS = {
    '软件工程': ['Java', 'Python', '前端', '后端', '测试', '数据库', 'C++'],
    '计算机科学': ['Java', 'Python', '算法', 'Linux', '数据库', 'C++'],
    '计算机': ['Java', 'Python', '算法', 'Linux', '数据库'],
    '大数据': ['Hadoop', 'Spark', 'Hive', 'Python', 'SQL', '数据仓库'],
    '数据科学': ['数据分析', 'Python', 'SQL', '机器学习'],
    '人工智能': ['机器学习', '深度学习', 'Python', '算法', 'PyTorch'],
    '电子信息': ['嵌入式', 'C++', 'Linux', '单片机'],
    '通信': ['通信', 'C++', 'Linux', '嵌入式'],
    '自动化': ['嵌入式', 'C++', 'PLC'],
    '数学': ['算法', 'Python', '数据分析', '机器学习'],
    '统计': ['数据分析', 'SQL', 'Python', '机器学习'],
    '市场营销': ['市场', '运营', '销售'],
    '电子商务': ['运营', '数据分析', '新媒体'],
    '会计': ['财务', '会计'],
    '机械': ['机械', '结构'],
    '英语': ['翻译', '外贸']
  };
  const QA_STOP_WORDS = ['专业', '学生', '毕业', '就业', '找工作', '什么工作', '哪些', '怎么',
    '如何', '应该', '可以', '适合', '目前', '现在', '一般', '这个', '那个', '问题', '请问',
    '推荐', '岗位', '职位', '工作', '方向', '前景', '情况', '需要', '要求', '掌握', '学习'];

  function softAnswer(question, intentInfo, t0) {
    const lower = question.toLowerCase();
    const tokens = [];
    Object.keys(MAJOR_SKILLS).forEach(major => {
      if (question.indexOf(major) >= 0) tokens.push.apply(tokens, MAJOR_SKILLS[major]);
    });
    Q_NODES.forEach(n => {
      if (n.type === 'Skill' && n.name.length >= 2 && lower.indexOf(n.name.toLowerCase()) >= 0)
        tokens.push(n.name);
    });
    const uniq = Array.from(new Set(tokens))
      .filter(t => t && QA_STOP_WORDS.indexOf(t) < 0);
    const scored = [];
    if (uniq.length) {
      JOB_CATALOG.forEach(job => {
        const hay = (job.name + ' ' + job.keyword + ' ' + job.skills.join(' ') + ' ' +
          (job.description || '')).toLowerCase();
        let hit = 0;
        uniq.forEach(t => { if (hay.indexOf(String(t).toLowerCase()) >= 0) hit += 1; });
        if (hit) scored.push({ job: job, hit: hit });
      });
      scored.sort((a, b) => b.hit - a.hit || b.job.salaryMax - a.job.salaryMax);
    }

    const major = Object.keys(MAJOR_SKILLS).find(k => question.indexOf(k) >= 0);
    if (scored.length) {
      // 命中多个技能词的职位优先，避免仅靠通用词命中的噪声结果
      const strong = scored.filter(x => x.hit >= 2);
      const pool = strong.length >= 3 ? strong : scored;
      const top = pool.slice(0, 4);
      const stat = { channel: 'community', channel_label: '语义扩展', relevance: 0.9,
        text: '按「专业 / 关键词 → 技能」扩展（' + uniq.slice(0, 5).join('、') +
          '）共匹配 ' + pool.length + ' 个职位' };
      const evidence = [stat].concat(top.map(x => ({
        channel: 'semantic', channel_label: '语义扩展',
        text: x.job.name + '｜' + (x.job.city || '城市未知') + '｜' + (x.job.company || '企业未收录') +
          '｜薪资 ' + (x.job.salaryText || '面议') +
          (x.job.skills.length ? '｜技能 ' + x.job.skills.slice(0, 4).join('/') : ''),
        relevance: Math.min(0.86, 0.56 + x.hit * 0.07),
        sources: x.job.sources
      })));
      const lead = major
        ? '问题中的“' + major + '”没有直接作为图谱实体收录，我按「专业 → 技能」扩展（' +
          uniq.slice(0, 5).join('、') + '）在图谱中做了语义匹配，代表性职位如下：'
        : '没有直接命中实体，我按关键词扩展（' + uniq.slice(0, 5).join('、') +
          '）做了语义匹配，代表性职位如下：';
      const answer = lead + top.map((x, i) => x.job.name + '（' + (x.job.city || '城市未知') +
        '，' + (x.job.salaryText || '面议') + '）[E' + (i + 2) + ']').join('；') +
        '。同类职位图谱中共 ' + pool.length + ' 个 [E1]，可到「职位检索」查看完整要求，' +
        '或在「求职诊断」录入技能获取匹配度。';
      const result = makeResult(question, intentInfo, [], evidence, answer, false, '', t0);
      result.generator = 'browser-graph-semantic-fallback';
      return result;
    }

    // 没有可扩展线索：用图谱统计给出通用就业建议（仍给证据，不拒答）
    const cityCount = {}, skillCount = {};
    JOB_CATALOG.forEach(job => {
      if (job.city) cityCount[job.city] = (cityCount[job.city] || 0) + 1;
      job.skills.forEach(s => { skillCount[s] = (skillCount[s] || 0) + 1; });
    });
    const topCity = Object.entries(cityCount).sort((a, b) => b[1] - a[1]).slice(0, 3);
    const topSkill = Object.entries(skillCount).sort((a, b) => b[1] - a[1]).slice(0, 5);
    const withSalary = JOB_CATALOG.filter(j => j.salaryMax > 0);
    const avg = withSalary.length
      ? Math.round(withSalary.reduce((s, j) => s + j.salaryMax, 0) / withSalary.length) : 0;
    const evidence = [
      { channel: 'community', channel_label: '图谱统计', relevance: 0.9,
        text: '图谱共收录 ' + JOB_CATALOG.length + ' 个职位，覆盖 ' +
          Object.keys(skillCount).length + ' 类技能' },
      { channel: 'community', channel_label: '图谱统计', relevance: 0.88,
        text: '需求最高的技能：' + topSkill.map(x => x[0] + ' ' + x[1] + ' 个职位').join('、') },
      { channel: 'community', channel_label: '图谱统计', relevance: 0.86,
        text: '职位最多的城市：' + topCity.map(x => x[0] + ' ' + x[1] + ' 个').join('、') +
          '，平均月薪约 ' + Math.round(avg / 1000) + 'K' }
    ];
    const answer = '这个问题没有直接匹配到图谱中的职位或技能实体，以下是基于图谱统计的通用建议：' +
      '当前图谱覆盖 ' + JOB_CATALOG.length + ' 个职位 [E1]；需求最高的技能是 ' +
      topSkill.map(x => x[0]).join('、') + ' [E2]；职位主要集中在 ' +
      topCity.map(x => x[0]).join('、') + '，平均月薪约 ' + Math.round(avg / 1000) + 'K [E3]。' +
      '可以把问题说得更具体，例如“软件工程专业适合什么职位”“数据分析师需要哪些技能”。';
    const result = makeResult(question, intentInfo, [], evidence, answer, false, '', t0);
    result.generator = 'browser-graph-stat-fallback';
    return result;
  }

  function freeAnswer(question) {
    const t0 = performance.now();
    let intentInfo = detectIntent(question);
    let entities = linkEntities(question, intentInfo.intent);
    if (/(图谱|实体|关系)/.test(question) && /(多少|统计|一共|总共|分布|概况)/.test(question)) {
      intentInfo = { intent: 'stat', label: INTENT_LABELS.stat, confidence: 0.85 };
      return globalStats(question, intentInfo, t0);
    }
    const jobQuery = /(找什么工作|做什么工作|就业方向|职位推荐|岗位推荐|哪些.*(职位|岗位|工作)|相关.*(职位|岗位|工作)|可以.*找|能找.*工作|找.*(职位|岗位))/.test(question);
    if (jobQuery && ['other', 'stat', 'recommend'].indexOf(intentInfo.intent) >= 0) {
      intentInfo = { intent: 'recommend', label: INTENT_LABELS.recommend, confidence: 0.72 };
      entities = linkEntities(question, 'recommend');
    }
    if (intentInfo.intent === 'stat' && /(图谱|实体|关系)/.test(question))
      return globalStats(question, intentInfo, t0);
    if (intentInfo.intent === 'process' && entities.length &&
        entities.every(e => ['招聘', '面试', '笔试', '入职'].indexOf(e.name) >= 0)) entities = [];
    if (intentInfo.intent === 'process' && !entities.length) {
      const ev = genericProcess();
      if (ev) return makeResult(question, intentInfo, [], [ev], ev.text + ' [E1]。', false, '', t0);
    }
    if (!entities.length)
      return softAnswer(question, intentInfo, t0);
    if (entities[0].lexical_score < 0.45)
      return softAnswer(question, intentInfo, t0);
    if (intentInfo.intent === 'recommend') {
      const result = answerJobs(question, intentInfo, entities, t0);
      if (result) return result;
    }
    const result = answerEntities(question, intentInfo, entities, t0);
    if (result) return result;
    if (intentInfo.intent === 'process') {
      const ev = genericProcess();
      if (ev) return makeResult(question, intentInfo, entities, [ev],
        '该实体未收录专属招聘流程；' + ev.text + ' [E1]。', false, '', t0);
    }
    // 关系证据不足时，退回职位证据（含薪资、城市、企业、技能）
    const jobFallback = answerJobs(question, intentInfo, entities, t0);
    if (jobFallback) return jobFallback;
    return softAnswer(question, intentInfo, t0);
  }
  window.__freeAnswer = freeAnswer;

  function subgraph(ids, hops) {
    const keep = new Set(ids);
    let frontier = new Set(ids);
    for (let h = 0; h < hops; h++) {
      const nxt = new Set();
      frontier.forEach(id => (ADJ[id] || []).forEach(x => { if (!keep.has(x.o)) nxt.add(x.o); }));
      nxt.forEach(x => keep.add(x));
      frontier = nxt;
      if (keep.size > MAX_SUBGRAPH) break;
    }
    const arr = Array.from(keep).slice(0, MAX_SUBGRAPH);
    const inSet = new Set(arr);
    const nodes = arr.filter(id => NODES[id]).map(id => full(NODES[id]));
    const seen = new Set(), edges = [];
    arr.forEach(id => (ADJ[id] || []).forEach(x => {
      if (!inSet.has(x.o)) return;
      const key = (id < x.o ? id + '|' + x.o : x.o + '|' + id) + '|' + x.l;
      if (seen.has(key)) return;
      seen.add(key);
      edges.push({ id: key, subject: id, object: x.o, type: x.l, type_label: x.l });
    }));
    return { nodes, edges };
  }

  function handle(path, pms, method, body) {
    if (method === 'GET') {
      if (path === '/health') return ok(D.health);
      if (path === '/ontology') return ok(D.ontology);
      if (path === '/graph') {
        const limit = Number(pms.get('limit') || 50);
        const nodes = D.graph.nodes.slice(0, limit);
        const keep = new Set(nodes.map(n => n.id));
        const edges = D.graph.edges.filter(e => keep.has(e.subject) && keep.has(e.object));
        return ok({ nodes, edges, truncated: D.graph.truncated });
      }
      if (path === '/graph/subgraph') {
        const ids = (pms.get('ids') || '').split(/[,，]/).filter(Boolean);
        if (!ids.length) return bad(400, 'ids 不能为空');
        return ok(subgraph(ids, Number(pms.get('hops') || 1)));
      }
      if (path.startsWith('/graph/entity/')) {
        const id = decodeURIComponent(path.slice('/graph/entity/'.length));
        if (DETAILS[id]) return ok(DETAILS[id]);
        if (NODES[id]) return ok({ entity: full(NODES[id]), relations: [], communities: [] });
        return bad(404, '静态演示版未收录该实体（快照仅覆盖约 350 个代表实体）');
      }
      if (path === '/entities') {
        const type = pms.get('type') || '';
        const q = (pms.get('q') || '').trim();
        const limit = Number(pms.get('limit') || 50);
        const offset = Number(pms.get('offset') || 0);
        let items = LIST.slice();
        if (type) items = items.filter(e => e.type === type);
        if (q) items = items.filter(e => e.name.indexOf(q) >= 0 ||
          (e.aliases || []).some(a => a.indexOf(q) >= 0));
        return ok({ total: items.length, items: items.slice(offset, offset + limit) });
      }
      if (path === '/conflicts') return ok(D.conflicts);
      if (path === '/docs') return ok(D.docs);
      if (path === '/stats') return ok(D.stats);
      if (path === '/logs') return ok({ items: D.logs.items.slice(0, Number(pms.get('limit') || 30)) });
      if (path === '/feedback/wrong-cases')
        return ok({ items: D.wrong_cases.items.slice(0, Number(pms.get('limit') || 30)) });
      if (path === '/candidates') return ok(D.candidates);
      if (path === '/skill-rules') return ok(D.skill_rules);
      if (path === '/recommend') {
        const uid = pms.get('user_id') || 'c_demo';
        return ok(D.recommend[uid] || { strategy: '快照', cold_start: false, items: [] });
      }
      if (path === '/build/report') return ok({ ok: true, built_at: D.meta.built_at });
    }

    if (method === 'POST' && path === '/qa') {
      let question = '';
      try { question = (JSON.parse(body || '{}').question || '').trim(); } catch (e) {}
      if (!question) return bad(400, '问题不能为空');
      if (!/[A-Za-z0-9\u4e00-\u9fff]/.test(question))
        return bad(400, '问题需包含至少一个汉字、字母或数字');
      const hit = D.qa[question];
      if (hit) return ok(hit);
      if (!Q) return bad(503, '自由提问图谱索引未加载，请刷新页面后重试');
      return ok(freeAnswer(question));
    }
    if (method === 'POST' && path === '/feedback') {
      return ok({ ok: true, log_id: (function () {
        try { return JSON.parse(body || '{}').log_id || ''; } catch (e) { return ''; }
      })(), note: '演示快照：反馈未落库' });
    }
    return bad(503, '静态演示版为只读快照，' + method + ' ' + path +
      ' 需在本地运行后端（python run.py）后使用');
  }

  const realFetch = window.fetch ? window.fetch.bind(window) : null;
  window.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    const method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    if (url.indexOf('/api/') < 0) {
      return realFetch ? realFetch(input, init) : Promise.reject(new Error('no fetch'));
    }
    const qIndex = url.indexOf('?');
    const path = qIndex >= 0 ? url.slice('/api'.length, qIndex) : url.slice('/api'.length);
    const pms = new URLSearchParams(qIndex >= 0 ? url.slice(qIndex + 1) : '');
    return Promise.resolve(handle(path, pms, method, init && init.body));
  };
})();

/* ===================================================================
 * 界面层：工作台 / AI 问答 / 职位检索 / 求职诊断 / 知识图谱 / 知识库 / 运营 / 架构
 * =================================================================== */
const { createApp } = Vue;

async function api(path, options = {}) {
  const resp = await fetch('/api' + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.detail || ('请求失败 ' + resp.status));
  return data;
}

const TYPE_COLORS = ['#2f6bff', '#16a34a', '#f59e0b', '#8b5cf6', '#06b6d4',
  '#ef4444', '#ec4899', '#64748b', '#84cc16', '#f97316'];

createApp({
  data() {
    return {
      nav: 'dashboard',
      // 登录
      auth: { user: null, mode: 'code', phone: '', code: '', password: '',
        role: 'jobseeker', error: '', loading: false, countdown: 0, users: {} },
      userMenu: false,
      // 大模型 API 接入（OpenAI 兼容协议）
      llm: { enabled: false, apiKey: '', model: 'deepseek-chat',
        baseUrl: 'https://api.deepseek.com/v1', show: false, testing: false, status: '' },
      health: null,
      builtAt: (window.DEMO_DATA.meta || {}).built_at || '',
      lineage: window.DEMO_DATA.lineage || {},
      ontology: { entities: [], relations: [] },
      // 工作台
      dash: { jobCount: 0, companyCount: 0, skillCount: 0, cityCount: 0,
        avgSalary: 0, cityTop: [], skillTop: [], salary: [], types: [], donut: '' },
      // 问答
      messages: [],
      question: '',
      chatLoading: false,
      qaResult: null,
      feedbackMsg: '',
      lastQuestion: '',
      sampleQuestions: [
        '大数据开发工程师的薪资是多少？',
        '数据分析师需要掌握哪些技能？',
        'Java开发工程师在哪些城市招聘？',
        '数据科学与大数据技术毕业的学生应该找什么工作？',
        '张伟适合什么职位？',
        '知识图谱里一共有多少个职位？'
      ],
      // 职位检索
      search: { q: '', city: '', skill: '', minSalary: '', experience: '', education: '' },
      searchLimit: 20,
      selectedJob: null,
      cityOptions: [],
      skillOptions: [],
      experienceOptions: [],
      educationOptions: [],
      // 求职诊断
      diag: { skills: '', city: '', salary: '', education: '' },
      diagResult: null,
      diagDone: false,
      seedCandidates: [],
      // 图谱
      graphQuery: '',
      graphHops: 1,
      graphData: { nodes: [], edges: [] },
      visibleTypes: new Set(),
      hoverNode: null,
      hoverTip: { x: 0, y: 0 },
      selectedNode: null,
      // 知识库
      kbTab: 'entities',
      entityQuery: '',
      entityType: '',
      entityList: [],
      allEntities: [],
      entityDetail: null,
      editForm: { name: '', type: 'Skill', propsText: '{}' },
      newEntity: { name: '', type: 'Skill' },
      relForm: { subject_id: '', object_id: '', type: 'REQUIRE' },
      conflicts: {},
      docs: [],
      newDoc: { title: '', content: '' },
      buildOptions: { use_mapreduce: true, workers: 4, run_align: true, use_llm: false,
        source: 'real', real_jobs: 0, extract_docs: 0 },
      building: false,
      buildResult: null,
      benchmarkResult: null,
      benchmarking: false,
      // 运营
      ops: { total_qa: 0, reject_rate: 0, avg_latency_ms: 0, avg_confidence: 0,
        likes: 0, dislikes: 0, like_rate: 0, wrong_case_count: 0,
        intent_distribution: {} },
      logs: [],
      wrongCases: [],
      candidates: [],
      selectedCandidate: '',
      recResult: null,
      skillRules: [],
      toast: ''
    };
  },
  computed: {
    roleLabel() {
      return this.auth.user && this.auth.user.role === 'recruiter' ? '招聘方' : '求职者';
    },
    navTitle() {
      return {
        dashboard: '数据工作台', qa: 'AI 智能问答', diagnose: '求职诊断',
        search: '职位检索', graph: '知识图谱', kb: '图谱维护',
        ops: '运营分析', arch: '系统架构'
      }[this.nav] || '数据工作台';
    },
    maxIntent() {
      const vals = Object.values(this.ops.intent_distribution || {});
      return Math.max(1, ...vals);
    },
    searchAll() {
      const f = this.search;
      const q = (f.q || '').trim().toLowerCase();
      const min = Number(f.minSalary) || 0;
      return (window.JOB_CATALOG || []).filter(j => {
        if (f.city && j.city !== f.city) return false;
        if (f.skill && !j.skills.some(s => s.toLowerCase().indexOf(f.skill.toLowerCase()) >= 0)) return false;
        if (min && j.salaryMax < min) return false;
        if (f.experience && j.experience !== f.experience) return false;
        if (f.education && j.education !== f.education) return false;
        if (q) {
          const hay = (j.name + ' ' + j.company + ' ' + j.city + ' ' + j.keyword + ' ' +
            j.skills.join(' ') + ' ' + (j.description || '')).toLowerCase();
          if (hay.indexOf(q) < 0) return false;
        }
        return true;
      });
    }
  },
  created() {
    this.restoreAuth();
    this.restoreLlm();
  },
  async mounted() {
    this.initFilterOptions();
    await this.loadOntology();
    this.buildDashboard();
    await this.refreshHealth();
    this.loadDocs();
    this.loadEntities();
    this.loadConflicts();
    this.loadOps();
    this.$nextTick(() => this.drawGraph());
  },
  methods: {
    /* ---------------- 登录 / 注册 ---------------- */
    setAuthMode(mode) {
      this.auth.mode = mode;
      this.auth.error = '';
    },
    sendCode() {
      if (!/^1[3-9]\d{9}$/.test(this.auth.phone)) {
        this.auth.error = '请输入正确的 11 位手机号';
        return;
      }
      this.auth.error = '';
      this.notify('演示验证码：8888');
      this.auth.countdown = 60;
      if (this.codeTimer) clearInterval(this.codeTimer);
      this.codeTimer = setInterval(() => {
        this.auth.countdown -= 1;
        if (this.auth.countdown <= 0) {
          clearInterval(this.codeTimer);
          this.codeTimer = null;
        }
      }, 1000);
    },
    doLogin() {
      const phone = this.auth.phone;
      if (!/^1[3-9]\d{9}$/.test(phone)) {
        this.auth.error = '请输入正确的 11 位手机号';
        return;
      }
      if (this.auth.mode === 'code') {
        if (this.auth.code !== '8888') {
          this.auth.error = '验证码不正确（演示验证码固定为 8888）';
          return;
        }
      } else if (this.auth.password !== '123456') {
        this.auth.error = '密码不正确（演示密码固定为 123456）';
        return;
      }
      this.auth.error = '';
      this.auth.loading = true;
      setTimeout(() => {
        this.auth.loading = false;
        this.enterApp(phone, this.auth.role);
      }, 320);
    },
    quickLogin(role) {
      this.enterApp('13800001234', role);
    },
    guestLogin() {
      this.enterApp('', 'jobseeker', true);
    },
    enterApp(phone, role, guest) {
      const users = this.auth.users || {};
      const known = users[phone] || {};
      const name = guest ? '游客用户'
        : (known.name || (role === 'recruiter' ? '招聘方' : '求职者') + phone.slice(-4));
      const user = {
        phone: phone, name: name, role: role, guest: !!guest,
        avatar: (name.match(/[\u4e00-\u9fa5]/g) || []).slice(-2).join('') || name.slice(0, 2),
        login_at: Date.now()
      };
      users[phone || 'guest'] = { name: name, role: role };
      this.auth.users = users;
      this.auth.user = user;
      this.auth.error = '';
      this.auth.code = '';
      this.auth.password = '';
      this.auth.countdown = 0;
      if (this.codeTimer) { clearInterval(this.codeTimer); this.codeTimer = null; }
      this.userMenu = false;
      this.nav = 'dashboard';
      try {
        localStorage.setItem('zp_auth', JSON.stringify({ user: user, users: users }));
      } catch (e) { /* 隐私模式下忽略 */ }
      this.notify(guest ? '已进入游客模式' : '欢迎回来，' + name);
    },
    switchRole() {
      if (!this.auth.user) return;
      const nav = this.nav;
      const role = this.auth.user.role === 'recruiter' ? 'jobseeker' : 'recruiter';
      this.enterApp(this.auth.user.phone, role);
      this.nav = nav;
      this.notify('已切换为' + this.roleLabel);
    },
    logout() {
      this.auth.user = null;
      this.userMenu = false;
      this.auth.mode = 'code';
      this.auth.phone = '';
      this.auth.code = '';
      this.auth.password = '';
      this.auth.error = '';
      try { localStorage.removeItem('zp_auth'); } catch (e) { /* ignore */ }
      this.notify('已退出登录');
    },
    restoreAuth() {
      try {
        const raw = localStorage.getItem('zp_auth');
        if (!raw) return;
        const saved = JSON.parse(raw);
        if (saved && saved.user) {
          this.auth.user = saved.user;
          this.auth.users = saved.users || {};
        }
      } catch (e) { /* ignore */ }
    },

    /* ---------------- 大模型 API 接入（OpenAI 兼容） ---------------- */
    restoreLlm() {
      try {
        const raw = localStorage.getItem('zp_llm');
        if (!raw) return;
        const cfg = JSON.parse(raw);
        this.llm.baseUrl = cfg.baseUrl || this.llm.baseUrl;
        this.llm.model = cfg.model || this.llm.model;
        this.llm.apiKey = cfg.apiKey || '';
        this.llm.enabled = !!this.llm.apiKey;
      } catch (e) { /* ignore */ }
    },
    saveLlm() {
      if (!this.llm.apiKey.trim()) {
        this.llm.status = '请填写 API Key';
        return;
      }
      this.llm.status = '';
      this.llm.enabled = true;
      try {
        localStorage.setItem('zp_llm', JSON.stringify({ baseUrl: this.llm.baseUrl,
          model: this.llm.model, apiKey: this.llm.apiKey }));
      } catch (e) { /* ignore */ }
      this.llm.show = false;
      this.notify('已启用大模型：' + this.llm.model);
    },
    disableLlm() {
      this.llm.enabled = false;
      this.llm.apiKey = '';
      this.llm.status = '';
      this.llm.show = false;
      try { localStorage.removeItem('zp_llm'); } catch (e) { /* ignore */ }
      this.notify('已切换回本地图谱模式');
    },
    async callLlm(messages, timeoutMs) {
      const base = (this.llm.baseUrl || '').replace(/\/+$/, '');
      const url = /\/chat\/completions$/.test(base) ? base : base + '/chat/completions';
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), timeoutMs || 45000);
      try {
        const resp = await fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json',
            Authorization: 'Bearer ' + this.llm.apiKey },
          body: JSON.stringify({ model: this.llm.model, temperature: 0.3,
            messages: messages }),
          signal: ctrl.signal
        });
        if (!resp.ok) {
          let detail = '';
          try { detail = (await resp.json()).error.message; } catch (e) { /* ignore */ }
          throw new Error('HTTP ' + resp.status + (detail ? '：' + detail : ''));
        }
        const data = await resp.json();
        const msg = data.choices && data.choices[0] && data.choices[0].message;
        return (msg && msg.content ? msg.content : '').trim();
      } finally {
        clearTimeout(timer);
      }
    },
    async testLlm() {
      if (!this.llm.apiKey.trim()) {
        this.llm.status = '请先填写 API Key';
        return;
      }
      this.llm.testing = true;
      this.llm.status = '正在测试连接…';
      try {
        const txt = await this.callLlm([{ role: 'user', content: '只回复两个字：可用' }], 30000);
        this.llm.status = txt ? '连接成功，模型返回：' + txt.slice(0, 40) : '连接成功（返回为空）';
      } catch (e) {
        this.llm.status = '连接失败：' + e.message +
          '（若是 CORS 限制，请填写允许跨域的代理地址）';
      } finally {
        this.llm.testing = false;
      }
    },
    llmContext(result) {
      const lines = (result.evidence || []).slice(0, 8).map(ev => '[' + ev.id + '] ' + ev.text);
      const d = this.dash;
      if (d && d.jobCount) {
        lines.push('[统计] 图谱覆盖 ' + d.jobCount + ' 个职位，平均月薪约 ' +
          (d.avgSalary ? Math.round(d.avgSalary / 1000) : 0) + 'K；技能需求前列：' +
          (d.skillTop || []).slice(0, 5).map(x => x.name).join('、') +
          '；城市分布前列：' + (d.cityTop || []).slice(0, 5).map(x => x.name).join('、'));
      }
      return lines.join('\n');
    },
    async llmAnswer(question, result) {
      const sys = '你是招聘领域的知识图谱问答助手。只能依据【图谱证据】作答，引用证据编号如 [E1]；' +
        '证据不足时给出保守的通用就业建议，并说明这是推断；不要编造公司、薪资或统计数字；' +
        '回答控制在 260 字内，使用简体中文。';
      const user = '【图谱证据】\n' + (this.llmContext(result) || '（无）') +
        '\n\n【用户问题】' + question;
      const text = await this.callLlm([
        { role: 'system', content: sys },
        { role: 'user', content: user }
      ]);
      if (!text) throw new Error('返回内容为空');
      return text;
    },
    notify(msg) {
      this.toast = msg;
      setTimeout(() => { if (this.toast === msg) this.toast = ''; }, 3200);
    },
    switchNav(nav) {
      this.nav = nav;
      if (nav === 'graph') {
        this.$nextTick(() => {
          if (!this.graphData.nodes.length) this.loadGraph();
          else this.drawGraph();
        });
      }
      if (nav === 'ops') this.loadOps();
      if (nav === 'kb') { this.loadDocs(); this.loadEntities(); this.loadConflicts(); }
      if (nav === 'dashboard') this.buildDashboard();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    },
    async refreshHealth() {
      try {
        this.health = await api('/health');
      } catch (e) { this.notify(e.message); }
    },
    async loadOntology() {
      try { this.ontology = await api('/ontology'); } catch (e) { this.notify(e.message); }
    },

    /* ---------------- 工作台 ---------------- */
    buildDashboard() {
      const G = window.GRAPH_INDEX || { nodes: [] };
      const jobs = window.JOB_CATALOG || [];
      const typeCount = {};
      G.nodes.forEach(n => { typeCount[n.type] = (typeCount[n.type] || 0) + 1; });
      const cityCount = {}, skillCount = {};
      let salarySum = 0, salaryN = 0;
      const buckets = [
        { label: '8K 以下', min: 0, max: 8000, count: 0 },
        { label: '8-12K', min: 8000, max: 12000, count: 0 },
        { label: '12-20K', min: 12000, max: 20000, count: 0 },
        { label: '20-30K', min: 20000, max: 30000, count: 0 },
        { label: '30K 以上', min: 30000, max: 1e9, count: 0 }
      ];
      jobs.forEach(j => {
        if (j.city) cityCount[j.city] = (cityCount[j.city] || 0) + 1;
        j.skills.forEach(s => { skillCount[s] = (skillCount[s] || 0) + 1; });
        const mid = j.salaryMin && j.salaryMax ? (j.salaryMin + j.salaryMax) / 2
          : (j.salaryMax || j.salaryMin);
        if (mid) {
          salarySum += mid; salaryN += 1;
          const b = buckets.find(x => mid >= x.min && mid < x.max);
          if (b) b.count += 1;
        }
      });
      const cityTop = Object.entries(cityCount).sort((a, b) => b[1] - a[1]).slice(0, 10);
      const skillTop = Object.entries(skillCount).sort((a, b) => b[1] - a[1]).slice(0, 10);
      const cityMax = Math.max(1, ...cityTop.map(x => x[1]));
      const skillMax = Math.max(1, ...skillTop.map(x => x[1]));
      const salaryMax = Math.max(1, ...buckets.map(x => x.count));
      const totalType = Math.max(1, G.nodes.length);
      const types = Object.entries(typeCount).sort((a, b) => b[1] - a[1]).map(([code, count], i) => {
        const meta = (this.ontology.entities || []).find(t => t.code === code);
        return { code, label: meta ? meta.label : code, count,
          pct: count / totalType * 100, color: (meta && meta.color) || TYPE_COLORS[i % TYPE_COLORS.length] };
      });
      let acc = 0;
      const parts = types.map(t => {
        const from = acc; acc += t.pct;
        return t.color + ' ' + from.toFixed(2) + '% ' + acc.toFixed(2) + '%';
      });
      this.dash = {
        jobCount: jobs.length,
        companyCount: typeCount.Company || 0,
        skillCount: typeCount.Skill || 0,
        cityCount: Object.keys(cityCount).length,
        avgSalary: salaryN ? Math.round(salarySum / salaryN) : 0,
        cityTop: cityTop.map(x => ({ name: x[0], count: x[1], pct: x[1] / cityMax * 100 })),
        skillTop: skillTop.map(x => ({ name: x[0], count: x[1], pct: x[1] / skillMax * 100 })),
        salary: buckets.map(x => ({ label: x.label, count: x.count, pct: x.count / salaryMax * 100 })),
        types,
        donut: parts.length ? 'conic-gradient(' + parts.join(',') + ')' : '#eef2fb'
      };
    },
    initFilterOptions() {
      const jobs = window.JOB_CATALOG || [];
      const cityCount = {}, skillCount = {}, expCount = {}, eduCount = {};
      jobs.forEach(j => {
        if (j.city) cityCount[j.city] = (cityCount[j.city] || 0) + 1;
        if (j.experience) expCount[j.experience] = (expCount[j.experience] || 0) + 1;
        if (j.education) eduCount[j.education] = (eduCount[j.education] || 0) + 1;
        j.skills.forEach(s => { skillCount[s] = (skillCount[s] || 0) + 1; });
      });
      this.cityOptions = Object.entries(cityCount).sort((a, b) => b[1] - a[1]).slice(0, 40).map(x => x[0]);
      this.skillOptions = Object.entries(skillCount).sort((a, b) => b[1] - a[1]).slice(0, 40).map(x => x[0]);
      this.experienceOptions = Object.entries(expCount).sort((a, b) => b[1] - a[1]).slice(0, 10).map(x => x[0]);
      this.educationOptions = Object.entries(eduCount).sort((a, b) => b[1] - a[1]).slice(0, 8).map(x => x[0]);
      const G = window.GRAPH_INDEX || { nodes: [], adj: [] };
      this.seedCandidates = G.nodes.filter(n => n.type === 'Candidate').map(n => {
        const skills = [];
        (G.adj[n.i] || []).forEach(r => {
          if (r.type === 'HAS') skills.push(G.nodes[r.other].name);
        });
        return { id: n.id, name: n.name, skills };
      });
    },
    openNav(nav) { this.switchNav(nav); },

    /* ---------------- 智能问答 ---------------- */
    renderAnswer(text) {
      const esc = (text || '').replace(/&/g, '&amp;').replace(/</g, '&lt;');
      return esc.replace(/\[E(\d+)\]/g, '<span class="cite">[E$1]</span>');
    },
    async ask(preset) {
      const q = (typeof preset === 'string' ? preset : this.question).trim();
      if (!q || this.chatLoading) return;
      this.question = '';
      this.messages.push({ role: 'user', text: q });
      this.chatLoading = true;
      this.feedbackMsg = '';
      const scroll = () => this.$nextTick(() => {
        const body = this.$refs.chatBody;
        if (body) body.scrollTop = body.scrollHeight;
      });
      scroll();
      try {
        let res = await api('/qa', { method: 'POST',
          body: JSON.stringify({ question: q, user_id: 'web_user' }) });
        // 多轮追问：本轮没链接到实体时，尝试结合上一轮问题重问
        if (res.rejected && this.lastQuestion &&
            /未在知识图谱中链接到相关实体/.test(res.reject_reason || '')) {
          const merged = this.lastQuestion + '，' + q;
          const retry = await api('/qa', { method: 'POST',
            body: JSON.stringify({ question: merged, user_id: 'web_user' }) });
          if (!retry.rejected) {
            retry.answer = '（已结合上一轮问题「' + this.lastQuestion + '」）' + retry.answer;
            retry.question = q;
            res = retry;
          }
        }
        // 已配置大模型：用图谱证据做 RAG 生成，失败自动回退本地答案
        if (!res.rejected && this.llm.enabled && this.llm.apiKey) {
          try {
            const text = await this.llmAnswer(q, res);
            res = Object.assign({}, res, { answer: text,
              generator: 'llm+' + this.llm.model });
          } catch (e) {
            this.notify('大模型调用失败，已回退本地图谱回答：' + e.message);
          }
        }
        this.qaResult = res;
        this.messages.push({ role: 'assistant', text: res.answer, result: res });
        if (!res.rejected) this.lastQuestion = q;
      } catch (e) {
        this.notify(e.message);
        this.messages.push({ role: 'assistant', text: '检索失败：' + e.message, result: null });
      } finally {
        this.chatLoading = false;
        scroll();
      }
    },
    clearChat() {
      this.messages = [];
      this.qaResult = null;
      this.lastQuestion = '';
      this.feedbackMsg = '';
    },
    async sendFeedback(rating) {
      if (!this.qaResult || !this.qaResult.log_id) return;
      try {
        await api('/feedback', { method: 'POST', body: JSON.stringify({
          log_id: this.qaResult.log_id, rating, user_id: 'web_user' }) });
        this.feedbackMsg = rating === 'like' ? '已记录：有帮助' : '已记录：进入错例回流';
        this.loadOps();
      } catch (e) { this.notify(e.message); }
    },

    /* ---------------- 职位检索 ---------------- */
    resetSearch() {
      this.search = { q: '', city: '', skill: '', minSalary: '', experience: '', education: '' };
      this.searchLimit = 20;
    },
    selectJob(job) {
      this.selectedJob = job;
      this.$nextTick(() => {
        const el = this.$refs.detailPanel;
        if (!el) return;
        const r = el.getBoundingClientRect();
        const topLimit = 76;
        const bottomLimit = window.innerHeight - 120;
        if (r.top < topLimit || r.top > bottomLimit) {
          el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      });
    },
    fmtSalary(job) {
      return job.salaryText || '面议';
    },

    /* ---------------- 求职诊断 ---------------- */
    fillSeed(seed) {
      this.diag.skills = seed.skills.join('、');
      this.notify('已带入「' + seed.name + '」的技能：' + seed.skills.join('、'));
    },
    runDiagnose() {
      const skills = this.diag.skills.split(/[,，、;；\s]+/).map(s => s.trim()).filter(Boolean);
      if (!skills.length) { this.notify('请至少填写一项技能'); return; }
      const city = this.diag.city;
      const expected = Number(this.diag.salary) || 0;
      const education = this.diag.education;
      const rows = [];
      (window.JOB_CATALOG || []).forEach(job => {
        const hit = job.skills.filter(s => skills.some(u =>
          s.toLowerCase().indexOf(u.toLowerCase()) >= 0 ||
          u.toLowerCase().indexOf(s.toLowerCase()) >= 0));
        const cityHit = city && job.city === city;
        if (!hit.length && !cityHit) return;
        const skillScore = Math.min(1, hit.length / Math.max(1, Math.min(5, job.skills.length))) * 60;
        const cityScore = city ? (cityHit ? 20 : 0) : 12;
        const salaryScore = expected ? (job.salaryMax >= expected ? 10 : 0) : 6;
        const eduScore = education ? (job.education === education ? 10 : 0) : 6;
        rows.push(Object.assign({}, job, {
          hitSkills: hit, score: Math.round(skillScore + cityScore + salaryScore + eduScore)
        }));
      });
      rows.sort((a, b) => b.score - a.score || b.hitSkills.length - a.hitSkills.length ||
        b.salaryMax - a.salaryMax);
      const top = rows.slice(0, 8);
      const gapCount = {};
      top.forEach(j => j.skills.forEach(s => {
        if (!skills.some(u => s.toLowerCase().indexOf(u.toLowerCase()) >= 0 ||
            u.toLowerCase().indexOf(s.toLowerCase()) >= 0)) {
          gapCount[s] = (gapCount[s] || 0) + 1;
        }
      }));
      const gap = Object.entries(gapCount).sort((a, b) => b[1] - a[1]).slice(0, 8).map(x => x[0]);
      const salaries = top.map(j => j.salaryMin && j.salaryMax ? (j.salaryMin + j.salaryMax) / 2 : 0)
        .filter(v => v > 0).sort((a, b) => a - b);
      const median = salaries.length ? Math.round(salaries[Math.floor(salaries.length / 2)]) : 0;
      const cityCount = {};
      top.forEach(j => { if (j.city) cityCount[j.city] = (cityCount[j.city] || 0) + 1; });
      const bestCity = Object.entries(cityCount).sort((a, b) => b[1] - a[1])[0];
      this.diagResult = { rows: top, gap, median, total: rows.length,
        city: city || '', bestCity: bestCity ? bestCity[0] : '', skills };
      this.diagDone = true;
    },
    resetDiagnose() {
      this.diag = { skills: '', city: '', salary: '', education: '' };
      this.diagResult = null;
      this.diagDone = false;
    },

    /* ---------------- 知识图谱 ---------------- */
    async loadGraph() {
      try {
        this.graphData = await api('/graph?limit=50');
        this.$nextTick(() => this.drawGraph());
      } catch (e) { this.notify(e.message); }
    },
    async loadSubgraph() {
      if (!this.graphQuery.trim()) { this.loadGraph(); return; }
      try {
        const found = await api('/entities?q=' + encodeURIComponent(this.graphQuery) + '&limit=1');
        if (!found.items.length) { this.notify('未找到匹配实体'); return; }
        const ent = found.items[0];
        this.graphData = await api('/graph/subgraph?ids=' + ent.id + '&hops=' + this.graphHops);
        this.$nextTick(() => this.drawGraph());
        this.selectEntity(ent.id);
      } catch (e) { this.notify(e.message); }
    },
    typeColor(type) {
      const t = (this.ontology.entities || []).find(x => x.code === type);
      return t ? t.color : '#94a3b8';
    },
    typeLabel(type) {
      const t = (this.ontology.entities || []).find(x => x.code === type);
      return t ? t.label : type;
    },
    toggleType(code) {
      const s = new Set(this.visibleTypes);
      if (s.has(code)) s.delete(code); else s.add(code);
      this.visibleTypes = s;
      this.drawGraph();
    },
    showAllTypes() {
      this.visibleTypes = new Set();
      this.drawGraph();
    },
    fitView() {
      this._view = null;
      this.drawGraph();
    },
    async loadSubgraphFromNode(id) {
      try {
        this.graphData = await api('/graph/subgraph?ids=' + id + '&hops=' + this.graphHops);
        this.selectedNode = this.graphData.nodes.find(n => n.id === id) || null;
        this.$nextTick(() => this.drawGraph());
      } catch (e) { this.notify(e.message); }
    },
    _computeLayout(rawNodes, rawEdges, W, H) {
      const nodes = rawNodes.map(nd => ({ ...nd, r: 5 + Math.min(9, (nd.degree || 1) * 0.8) }));
      const n = nodes.length;
      const map = {};
      nodes.forEach((nd, i) => { nd._i = i; map[nd.id] = nd; });
      const links = rawEdges
        .map(e => ({ s: map[e.subject], t: map[e.object], label: e.type_label }))
        .filter(l => l.s && l.t);
      nodes.forEach((nd, i) => {
        const a = (2 * Math.PI * i) / n;
        const r0 = Math.min(W, H) * 0.35;
        nd.x = W / 2 + Math.cos(a) * r0 + (Math.random() - 0.5) * 30;
        nd.y = H / 2 + Math.sin(a) * r0 + (Math.random() - 0.5) * 30;
      });
      const k = Math.sqrt((W * H) / n) * 0.9;
      let temp = k * 1.2;
      const iters = Math.min(500, 150 + n * 3);
      const disp = nodes.map(() => ({ x: 0, y: 0 }));
      for (let it = 0; it < iters; it++) {
        disp.forEach(d => { d.x = 0; d.y = 0; });
        for (let i = 0; i < n; i++) {
          for (let j = i + 1; j < n; j++) {
            const a = nodes[i], b = nodes[j];
            let dx = a.x - b.x, dy = a.y - b.y;
            let d2 = dx * dx + dy * dy;
            if (d2 < 0.01) { dx = Math.random() - 0.5; dy = Math.random() - 0.5; d2 = 0.01; }
            const d = Math.sqrt(d2);
            const f = 60 * k * k / d2 * (d > 3 * k ? 0.05 : 1);
            disp[i].x += (dx / d) * f; disp[i].y += (dy / d) * f;
            disp[j].x -= (dx / d) * f; disp[j].y -= (dy / d) * f;
          }
        }
        for (const l of links) {
          const dx = l.t.x - l.s.x, dy = l.t.y - l.s.y;
          const d = Math.sqrt(dx * dx + dy * dy) || 0.01;
          const f = 0.05 * (d - k) / d;
          disp[l.s._i].x += dx * f; disp[l.s._i].y += dy * f;
          disp[l.t._i].x -= dx * f; disp[l.t._i].y -= dy * f;
        }
        for (let i = 0; i < n; i++) {
          disp[i].x += (W / 2 - nodes[i].x) * 0.1;
          disp[i].y += (H / 2 - nodes[i].y) * 0.1;
        }
        for (let i = 0; i < n; i++) {
          const dl = Math.sqrt(disp[i].x * disp[i].x + disp[i].y * disp[i].y) || 0.01;
          nodes[i].x += (disp[i].x / dl) * Math.min(dl, temp);
          nodes[i].y += (disp[i].y / dl) * Math.min(dl, temp);
        }
        temp *= 0.97;
      }
      for (let p = 0; p < 40; p++) {
        let moved = false;
        for (let i = 0; i < n; i++) {
          for (let j = i + 1; j < n; j++) {
            const a = nodes[i], b = nodes[j];
            const minD = a.r + b.r + 8;
            let dx = b.x - a.x, dy = b.y - a.y;
            let d = Math.sqrt(dx * dx + dy * dy);
            if (d < 0.01) { dx = Math.random() - 0.5; dy = Math.random() - 0.5; d = 0.01; }
            if (d < minD) {
              const push = (minD - d) / 2;
              a.x -= (dx / d) * push; a.y -= (dy / d) * push;
              b.x += (dx / d) * push; b.y += (dy / d) * push;
              moved = true;
            }
          }
        }
        if (!moved) break;
      }
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      nodes.forEach(nd => {
        minX = Math.min(minX, nd.x); maxX = Math.max(maxX, nd.x);
        minY = Math.min(minY, nd.y); maxY = Math.max(maxY, nd.y);
      });
      return {
        nodes, links,
        bounds: { cx: (minX + maxX) / 2, cy: (minY + maxY) / 2,
          w: Math.max(1, maxX - minX), h: Math.max(1, maxY - minY) },
      };
    },
    drawGraph() {
      const canvas = this.$refs.canvas;
      if (!canvas) return;
      const wrap = canvas.parentElement;
      const dpr = window.devicePixelRatio || 1;
      const W = Math.max(1, wrap.clientWidth || 800);
      const H = 700;
      canvas.width = W * dpr; canvas.height = H * dpr;
      canvas.style.height = H + 'px';
      canvas.style.width = W + 'px';
      const ctx = canvas.getContext('2d');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);

      const rawNodes = this.graphData.nodes;
      if (!rawNodes.length) return;

      if (!this._layout || this._layout.ref !== rawNodes) {
        this._layout = this._computeLayout(rawNodes, this.graphData.edges, W, H);
        this._layout.ref = rawNodes;
        this._view = null;
      }
      const nodes = this._layout.nodes;
      const links = this._layout.links;

      if (!this._view) {
        const bb = this._layout.bounds;
        const z = Math.max(0.35, Math.min(1.6,
          Math.min((W - 70) / bb.w, (H - 70) / bb.h)));
        this._view = { zoom: z, panX: W / 2 - bb.cx * z, panY: H / 2 - bb.cy * z };
      }
      const { zoom, panX, panY } = this._view;

      ctx.save();
      ctx.translate(panX, panY);
      ctx.scale(zoom, zoom);

      const showAll = this.visibleTypes.size === 0;
      const visible = new Set(nodes.filter(n => showAll || this.visibleTypes.has(n.type)).map(n => n.id));
      const focusId = this._hoverId || (this.selectedNode && this.selectedNode.id);
      const neighbors = new Set();
      if (focusId) {
        neighbors.add(focusId);
        links.forEach(l => {
          if (l.s.id === focusId) neighbors.add(l.t.id);
          if (l.t.id === focusId) neighbors.add(l.s.id);
        });
      }
      const dimOthers = !!focusId;

      ctx.lineWidth = 1;
      links.forEach(l => {
        if (!visible.has(l.s.id) || !visible.has(l.t.id)) return;
        const onPath = !dimOthers || neighbors.has(l.s.id) && neighbors.has(l.t.id);
        ctx.strokeStyle = onPath ? 'rgba(99,110,140,0.4)' : 'rgba(99,110,140,0.06)';
        ctx.beginPath();
        ctx.moveTo(l.s.x, l.s.y);
        ctx.lineTo(l.t.x, l.t.y);
        ctx.stroke();
      });
      if (links.length <= 40) {
        ctx.font = '10px sans-serif';
        ctx.textAlign = 'center';
        ctx.fillStyle = 'rgba(107,114,128,0.7)';
        links.forEach(l => {
          if (!visible.has(l.s.id) || !visible.has(l.t.id)) return;
          ctx.fillText(l.label, (l.s.x + l.t.x) / 2, (l.s.y + l.t.y) / 2 - 3);
        });
      }

      nodes.forEach(nd => {
        if (!visible.has(nd.id)) return;
        const on = !dimOthers || neighbors.has(nd.id);
        ctx.beginPath();
        ctx.arc(nd.x, nd.y, nd.r, 0, Math.PI * 2);
        ctx.fillStyle = this.typeColor(nd.type);
        ctx.globalAlpha = on ? 1 : 0.18;
        ctx.fill();
        ctx.globalAlpha = 1;
        const isSel = this.selectedNode && this.selectedNode.id === nd.id;
        if (isSel) { ctx.strokeStyle = '#111827'; ctx.lineWidth = 2; ctx.stroke(); ctx.lineWidth = 1; }
        else if (this._hoverId === nd.id) { ctx.strokeStyle = '#111827'; ctx.lineWidth = 1.5; ctx.stroke(); }
      });

      const threshold = zoom > 1.3 ? 3 : 5;
      ctx.font = '11px "Microsoft YaHei"';
      ctx.textAlign = 'center';
      const placed = [];
      const ordered = [...nodes].sort((a, b) => {
        const an = neighbors.has(a.id) ? 1 : 0;
        const bn = neighbors.has(b.id) ? 1 : 0;
        return (bn - an) || ((b.degree || 1) - (a.degree || 1));
      });
      ordered.forEach(nd => {
        if (!visible.has(nd.id)) return;
        const isSel = this.selectedNode && this.selectedNode.id === nd.id;
        const isHover = this._hoverId === nd.id;
        const show = (nd.degree || 1) >= threshold || isSel || isHover
          || (dimOthers && neighbors.has(nd.id));
        if (!show) return;
        const label = nd.name.length > 8 ? nd.name.slice(0, 7) + '…' : nd.name;
        const w = ctx.measureText(label).width + 4;
        const box = { x1: nd.x - w / 2, y1: nd.y - nd.r - 16, x2: nd.x + w / 2, y2: nd.y - nd.r - 2 };
        const overlap = placed.some(b => !(box.x2 < b.x1 || box.x1 > b.x2 || box.y2 < b.y1 || box.y1 > b.y2));
        if (overlap && !isSel && !isHover) return;
        placed.push(box);
        ctx.globalAlpha = (!dimOthers || neighbors.has(nd.id)) ? 1 : 0.25;
        ctx.fillStyle = 'rgba(255,255,255,0.9)';
        ctx.fillRect(box.x1, box.y1, w, 14);
        ctx.fillStyle = '#1f2937';
        ctx.fillText(label, nd.x, nd.y - nd.r - 5);
        ctx.globalAlpha = 1;
      });

      ctx.restore();
      this._nodes = nodes;

      if (!canvas._bound) {
        const toWorld = ev => {
          const rect = canvas.getBoundingClientRect();
          const v = this._view || { zoom: 1, panX: 0, panY: 0 };
          return { x: (ev.clientX - rect.left - v.panX) / v.zoom,
            y: (ev.clientY - rect.top - v.panY) / v.zoom };
        };
        canvas.addEventListener('click', ev => {
          if (this._justDragged) { this._justDragged = false; return; }
          const p = toWorld(ev);
          let best = null, bestD = 20;
          (this._nodes || []).forEach(nd => {
            const d = Math.hypot(nd.x - p.x, nd.y - p.y);
            if (d < bestD) { bestD = d; best = nd; }
          });
          if (best) this.selectEntity(best.id);
        });
        canvas.addEventListener('mousemove', ev => {
          const p = toWorld(ev);
          let hoverId = null, bestD = 14, hoverNd = null;
          (this._nodes || []).forEach(nd => {
            const d = Math.hypot(nd.x - p.x, nd.y - p.y);
            if (d < bestD) { bestD = d; hoverId = nd.id; hoverNd = nd; }
          });
          const rect = canvas.getBoundingClientRect();
          this.hoverTip = { x: ev.clientX - rect.left + 14, y: ev.clientY - rect.top + 14 };
          if (hoverId !== this._hoverId) {
            this._hoverId = hoverId;
            this.drawGraph();
          }
          this.hoverNode = hoverNd ? {
            id: hoverNd.id, name: hoverNd.name, type: hoverNd.type,
            degree: hoverNd.degree, confidence: hoverNd.confidence,
            aliases: hoverNd.aliases, props: hoverNd.props,
          } : null;
          if (!this._dragging) canvas.style.cursor = hoverId ? 'pointer' : 'grab';
        });
        canvas.addEventListener('mouseleave', () => {
          if (this._hoverId) { this._hoverId = null; this.hoverNode = null; this.drawGraph(); }
        });
        canvas.addEventListener('wheel', ev => {
          ev.preventDefault();
          const rect = canvas.getBoundingClientRect();
          const mx = ev.clientX - rect.left, my = ev.clientY - rect.top;
          const v = this._view;
          const delta = -ev.deltaY * 0.0015;
          const newZoom = Math.max(0.35, Math.min(4, v.zoom * (1 + delta)));
          const wx = (mx - v.panX) / v.zoom, wy = (my - v.panY) / v.zoom;
          v.zoom = newZoom;
          v.panX = mx - wx * newZoom;
          v.panY = my - wy * newZoom;
          this.drawGraph();
        }, { passive: false });
        canvas.addEventListener('mousedown', ev => {
          if (ev.button !== 0) return;
          const v = this._view;
          this._dragging = { x: ev.clientX, y: ev.clientY, panX: v.panX, panY: v.panY, moved: false };
        });
        window.addEventListener('mousemove', ev => {
          const ds = this._dragging;
          if (!ds) return;
          const dx = ev.clientX - ds.x, dy = ev.clientY - ds.y;
          if (Math.abs(dx) + Math.abs(dy) > 4) ds.moved = true;
          if (ds.moved) {
            this._view.panX = ds.panX + dx;
            this._view.panY = ds.panY + dy;
            canvas.style.cursor = 'grabbing';
            this.drawGraph();
          }
        });
        window.addEventListener('mouseup', () => {
          const ds = this._dragging;
          if (ds && ds.moved) this._justDragged = true;
          this._dragging = null;
          canvas.style.cursor = 'grab';
        });
        canvas.addEventListener('dblclick', () => {
          this._view = null;
          this.drawGraph();
        });
        this._ro = new ResizeObserver(() => {
          if (this.nav === 'graph' && this.graphData.nodes.length) this.drawGraph();
        });
        this._ro.observe(wrap);

        canvas._bound = true;
      }
    },

    /* ---------------- 知识库 ---------------- */
    async loadEntities() {
      try {
        const params = new URLSearchParams({ limit: 200 });
        if (this.entityType) params.set('type', this.entityType);
        if (this.entityQuery) params.set('q', this.entityQuery);
        const res = await api('/entities?' + params.toString());
        this.entityList = res.items;
        this.allEntities = (await api('/entities?limit=300')).items;
      } catch (e) { this.notify(e.message); }
    },
    async selectEntity(id) {
      try {
        this.entityDetail = await api('/graph/entity/' + id);
        const e = this.entityDetail.entity;
        this.selectedNode = (this.graphData.nodes.find(n => n.id === id)) || e;
        this.editForm = { name: e.name, type: e.type,
          propsText: JSON.stringify(e.props || {}, null, 2) };
        this.drawGraph();
      } catch (e) { this.notify(e.message); }
    },
    async saveEntity() {
      if (!this.entityDetail) return;
      let props = {};
      try { props = JSON.parse(this.editForm.propsText || '{}'); }
      catch (e) { this.notify('属性 JSON 格式错误'); return; }
      try {
        await api('/entities/' + this.entityDetail.entity.id, {
          method: 'PUT',
          body: JSON.stringify({ name: this.editForm.name, type: this.editForm.type, props })
        });
        this.notify('实体已更新');
        this.loadEntities(); this.selectEntity(this.entityDetail.entity.id);
      } catch (e) { this.notify(e.message); }
    },
    async createEntity() {
      if (!this.newEntity.name.trim()) return;
      try {
        await api('/entities', { method: 'POST', body: JSON.stringify(this.newEntity) });
        this.newEntity.name = '';
        this.notify('实体已创建');
        this.loadEntities();
      } catch (e) { this.notify(e.message); }
    },
    async removeEntity(id) {
      try {
        await api('/entities/' + id, { method: 'DELETE' });
        this.notify('实体及关联关系已删除');
        this.entityDetail = null;
        this.loadEntities(); this.loadGraph(); this.loadConflicts();
      } catch (e) { this.notify(e.message); }
    },
    async createRelation() {
      const f = this.relForm;
      if (!f.subject_id || !f.object_id) { this.notify('请选择主体与客体'); return; }
      try {
        await api('/relations', { method: 'POST', body: JSON.stringify(f) });
        this.notify('关系已创建');
        this.loadEntities();
        if (this.entityDetail) this.selectEntity(this.entityDetail.entity.id);
      } catch (e) { this.notify(e.message); }
    },
    async removeRelation(id) {
      try {
        await api('/relations/' + id, { method: 'DELETE' });
        this.notify('关系已删除');
        if (this.entityDetail) this.selectEntity(this.entityDetail.entity.id);
      } catch (e) { this.notify(e.message); }
    },
    async loadConflicts() {
      try { this.conflicts = await api('/conflicts'); } catch (e) { this.notify(e.message); }
    },
    async loadDocs() {
      try {
        const res = await api('/docs');
        this.docs = res.items;
      } catch (e) { this.notify(e.message); }
    },
    async addDoc() {
      if (!this.newDoc.title.trim() || !this.newDoc.content.trim()) {
        this.notify('标题和内容不能为空'); return;
      }
      try {
        await api('/docs', { method: 'POST', body: JSON.stringify(this.newDoc) });
        this.newDoc = { title: '', content: '' };
        this.notify('文档已新增，请重新构建图谱');
        this.loadDocs();
      } catch (e) { this.notify(e.message); }
    },
    async deleteDoc(id) {
      try {
        await api('/docs/' + id, { method: 'DELETE' });
        this.notify('文档已删除');
        this.loadDocs();
      } catch (e) { this.notify(e.message); }
    },
    async runBuild() {
      this.building = true;
      try {
        this.buildResult = await api('/build', { method: 'POST',
          body: JSON.stringify(this.buildOptions) });
        this.notify('知识图谱构建完成');
        await this.refreshHealth();
        this.loadEntities(); this.loadConflicts(); this.loadDocs();
      } catch (e) { this.notify(e.message); }
      finally { this.building = false; }
    },
    async runBenchmark() {
      this.benchmarking = true;
      try {
        this.benchmarkResult = await api(
          '/benchmark/mapreduce?workers=' + this.buildOptions.workers +
          '&copies=20&chunk_repeat=4');
        this.notify('加速比实验完成');
      } catch (e) { this.notify(e.message); }
      finally { this.benchmarking = false; }
    },

    /* ---------------- 运营 ---------------- */
    async loadOps() {
      try {
        const [stats, logs, wrong, cands, rules] = await Promise.all([
          api('/stats'), api('/logs?limit=20'), api('/feedback/wrong-cases?limit=20'),
          api('/candidates'), api('/skill-rules')
        ]);
        this.ops = stats;
        this.logs = logs.items;
        this.wrongCases = wrong.items;
        this.candidates = cands.items;
        this.skillRules = rules.rules.slice(0, 12);
        if (!this.selectedCandidate && this.candidates.length) {
          this.selectedCandidate = this.candidates[0].id;
          this.loadRecommend();
        }
      } catch (e) { this.notify(e.message); }
    },
    async loadRecommend() {
      if (!this.selectedCandidate) return;
      try {
        this.recResult = await api('/recommend?user_id=' +
          encodeURIComponent(this.selectedCandidate) + '&top_k=5');
      } catch (e) { this.notify(e.message); }
    }
  }
}).mount('#app');

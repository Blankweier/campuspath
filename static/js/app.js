/* 智学领航 CampusPath — 前端主逻辑 */
const { createApp, ref, reactive, computed, onMounted, nextTick, watch } = Vue;

const API = {
  health: () => fetch('/api/health').then(r => r.json()),
  students: () => fetch('/api/students').then(r => r.json()),
  generate: (sid) => fetch('/api/plan/generate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ student_id: sid }),
  }).then(async r => {
    if (!r.ok) throw new Error((await r.json()).detail || '生成失败');
    return r.json();
  }),
  chat: (sid, q) => fetch('/api/advisor/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ student_id: sid, question: q }),
  }).then(async r => {
    if (!r.ok) throw new Error((await r.json()).detail || '咨询失败');
    return r.json();
  }),
  docs: () => fetch('/api/knowledge/documents').then(r => r.json()),
  docChunks: (t) => fetch(`/api/knowledge/documents/${encodeURIComponent(t)}`).then(r => r.json()),
  search: (q) => fetch('/api/knowledge/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query: q, top_k: 5 }),
  }).then(r => r.json()),
  courses: () => fetch('/api/courses').then(r => r.json()),
  studentDetail: (sid) => fetch(`/api/students/${sid}`).then(r => r.json()),
  agentMeta: () => fetch('/api/agents/status').then(r => r.json()),
};

createApp({
  setup() {
    const route = ref('dashboard');
    const version = ref('1.0.0');
    const mode = ref('fallback');

    const navItems = [
      { route: 'dashboard', label: '工作台', icon: '◈' },
      { route: 'plan', label: '规划结果', icon: '▤' },
      { route: 'knowledge', label: '知识库', icon: '▣' },
      { route: 'data', label: '数据看板', icon: '◫' },
      { route: 'advisor', label: '智能咨询', icon: '◐' },
    ];

    const titles = {
      dashboard: '工作台', plan: '规划结果', knowledge: '知识库管理',
      data: '数据看板', advisor: '智能咨询',
    };
    const currentTitle = computed(() => titles[route.value] || '');

    // ---------------- 状态 ----------------
    const result = ref(null);
    const loading = ref(false);
    const studentId = ref('S2023001');
    const agents = ref([
      { name: 'ProfileAgent', label: '画像分析' },
      { name: 'CurriculumAgent', label: '培养方案' },
      { name: 'PlannerAgent', label: '规划排课' },
      { name: 'ValidatorAgent', label: '校验诊断' },
      { name: 'AdvisorAgent', label: '咨询说明' },
    ]);
    // 当前动画进度：已点亮的 trace 条数
    const traceProgress = ref(0);
    const toast = reactive({ show: false, msg: '', type: '' });
    let toastTimer = null;

    function showToast(msg, type = '') {
      toast.msg = msg; toast.type = type; toast.show = true;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => { toast.show = false; }, 3000);
    }

    // ---------------- 路由 ----------------
    function go(r) {
      route.value = r;
      window.location.hash = '#/' + r;
      nextTick(() => {
        if (r === 'plan') renderPlanCharts();
        if (r === 'data') renderDataCharts();
      });
    }

    // ---------------- Agent 链路 ----------------
    const traceList = computed(() => (result.value && result.value.agent_trace) || []);

    function nodeState(name, index) {
      const list = traceList.value;
      if (!list.length) return '';
      // 取该 Agent 最近一条 trace
      let last = null;
      let lastIdx = -1;
      list.forEach((t, i) => {
        if (t.agent === name) { last = t; lastIdx = i; }
      });
      if (!last) return '';
      if (lastIdx >= traceProgress.value) return '';
      return last.status; // done / error / retry
    }

    function nodeDuration(name) {
      const list = traceList.value;
      let total = 0;
      list.forEach(t => { if (t.agent === name) total += t.duration_ms || 0; });
      return total ? total + 'ms' : '';
    }

    function nodeSummary(name) {
      const list = traceList.value;
      let last = null;
      list.forEach(t => { if (t.agent === name) last = t; });
      if (!last) return '';
      return last.summary || '';
    }

    function isConnectorActive(i) {
      const nextAgent = agents.value[i + 1];
      if (!nextAgent) return false;
      const list = traceList.value;
      const idx = list.findIndex(t => t.agent === nextAgent.name);
      return idx >= 0 && idx < traceProgress.value;
    }

    // 按顺序播放 trace 动画
    async function playTrace() {
      const list = traceList.value;
      traceProgress.value = 0;
      for (let i = 0; i < list.length; i++) {
        await new Promise(r => setTimeout(r, 320));
        traceProgress.value = i + 1;
      }
    }

    // ---------------- 生成计划 ----------------
    async function regenerate() {
      if (loading.value) return;
      loading.value = true;
      traceProgress.value = 0;
      try {
        const data = await API.generate(studentId.value);
        result.value = data;
        await playTrace();
        showToast('规划完成', 'success');
        if (route.value === 'plan') nextTick(renderPlanCharts);
      } catch (e) {
        showToast(e.message || '生成失败', 'error');
      } finally {
        loading.value = false;
      }
    }

    const progressPct = computed(() => {
      if (!result.value) return 0;
      const p = result.value.profile;
      return Math.min(100, Math.round(p.credits_earned / p.credits_required * 100));
    });

    // ---------------- 图表 ----------------
    let charts = {};

    function disposeChart(id) {
      if (charts[id]) { charts[id].dispose(); delete charts[id]; }
    }

    function renderPlanCharts() {
      if (!result.value) return;
      const r = result.value;
      renderGantt(r);
      renderRadar(r);
      renderGraph(r);
    }

    function renderGantt(r) {
      const el = document.getElementById('chartGantt');
      if (!el) return;
      disposeChart('gantt');
      const chart = echarts.init(el);
      charts.gantt = chart;

      const sems = r.plan.semesters;
      const semLabels = sems.map(s => s.semester);
      // 收集所有课程名
      const courseNames = [];
      sems.forEach(s => s.courses.forEach(c => {
        if (!courseNames.includes(c.name)) courseNames.push(c.name);
      }));

      const moduleColor = {
        '通识必修': '#94a3b8', '学科基础': '#60a5fa', '专业核心': '#2f6fed',
        '专业选修': '#8b5cf6', '实践环节': '#f59e0b', '素质拓展': '#10b981',
      };

      const data = [];
      sems.forEach((s, si) => {
        s.courses.forEach(c => {
          const yi = courseNames.indexOf(c.name);
          data.push({
            value: [si, yi, si + 1],
            name: c.name,
            itemStyle: {
              color: c.is_retake ? '#dc2626' : (moduleColor[c.module] || '#64748b'),
            },
            course: c,
          });
        });
      });

      chart.setOption({
        tooltip: {
          formatter: (p) => {
            const c = p.data.course;
            return `<b>${c.name}</b><br/>${c.credits} 学分 · 难度 ${c.difficulty}<br/>`
              + `<span style="color:#6b7280;font-size:12px">${c.reason || ''}</span>`;
          },
        },
        grid: { left: 150, right: 30, top: 20, bottom: 60 },
        xAxis: {
          type: 'category', data: semLabels,
          axisLabel: { fontSize: 11, interval: 0, rotate: 20 },
          splitLine: { show: true, lineStyle: { color: '#f1f5f9' } },
        },
        yAxis: {
          type: 'category', data: courseNames,
          axisLabel: { fontSize: 10.5 },
          axisTick: { show: false },
        },
        dataZoom: [
          { type: 'slider', yAxisIndex: 0, width: 12, right: 6, start: 0, end: 60 },
        ],
        series: [{
          type: 'custom',
          renderItem: (params, api) => {
            const x = api.coord([api.value(0), api.value(1)]);
            const w = api.size([1, 0])[0] * 0.7;
            const h = Math.min(api.size([0, 1])[1] * 0.62, 20);
            return {
              type: 'rect',
              shape: { x: x[0] - w / 2, y: x[1] - h / 2, width: w, height: h, r: 3 },
              style: api.style(),
            };
          },
          encode: { x: 0, y: 1 },
          data,
        }],
      });
    }

    function renderRadar(r) {
      const el = document.getElementById('chartRadar');
      if (!el) return;
      disposeChart('radar');
      const chart = echarts.init(el);
      charts.radar = chart;

      const mods = r.diagnosis.modules;
      chart.setOption({
        tooltip: {},
        legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
        radar: {
          indicator: mods.map(m => ({ name: m.module, max: Math.max(m.required, m.earned) * 1.15 })),
          radius: '62%',
          axisName: { fontSize: 11, color: '#475569' },
          splitLine: { lineStyle: { color: '#e5e7eb' } },
          splitArea: { areaStyle: { color: ['#fff', '#fafbfc'] } },
        },
        series: [{
          type: 'radar',
          data: [
            {
              value: mods.map(m => m.required), name: '要求学分',
              lineStyle: { color: '#94a3b8', type: 'dashed' },
              areaStyle: { color: 'rgba(148,163,184,.12)' },
              itemStyle: { color: '#94a3b8' },
            },
            {
              value: mods.map(m => m.earned), name: '已修学分',
              lineStyle: { color: '#2f6fed', width: 2 },
              areaStyle: { color: 'rgba(47,111,237,.18)' },
              itemStyle: { color: '#2f6fed' },
            },
          ],
        }],
      });
    }

    function renderGraph(r) {
      const el = document.getElementById('chartGraph');
      if (!el) return;
      disposeChart('graph');
      const chart = echarts.init(el);
      charts.graph = chart;

      const passed = new Set(r.profile.passed_course_ids);
      const failed = new Set(r.profile.failed_course_ids);
      const planned = new Set();
      r.plan.semesters.forEach(s => s.courses.forEach(c => planned.add(c.course_id)));

      // 节点：已修 + 计划中，最多 40 个
      const nodes = [];
      const links = [];
      const added = new Set();

      function addNode(cid, name, module, credits) {
        if (added.has(cid)) return;
        added.add(cid);
        let color = '#cbd5e1';
        let cat = 3;
        if (failed.has(cid)) { color = '#dc2626'; cat = 2; }
        else if (planned.has(cid)) { color = '#2f6fed'; cat = 1; }
        else if (passed.has(cid)) { color = '#94a3b8'; cat = 0; }
        nodes.push({
          id: cid, name, symbolSize: 10 + credits * 2.2,
          itemStyle: { color },
          category: cat,
        });
      }

      // 从计划中取课程，带先修
      r.plan.semesters.forEach(s => {
        s.courses.forEach(c => {
          addNode(c.course_id, c.name, c.module, c.credits);
          (c.prerequisites || []).forEach(p => {
            if (passed.has(p)) addNode(p, p, '', 3);
            links.push({ source: p, target: c.course_id });
          });
        });
      });

      // 只保留两端都存在的边
      const validLinks = links.filter(l => added.has(l.source) && added.has(l.target));

      chart.setOption({
        tooltip: {
          formatter: (p) => p.dataType === 'node'
            ? `${p.name}` : `${p.data.source} → ${p.data.target}`,
        },
        legend: {
          bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 },
          data: ['已修', '计划中', '待重修', '其他'],
        },
        series: [{
          type: 'graph',
          layout: 'force',
          roam: true,
          draggable: true,
          categories: [{ name: '已修' }, { name: '计划中' }, { name: '待重修' }, { name: '其他' }],
          force: { repulsion: 180, edgeLength: [50, 120], gravity: 0.08 },
          label: {
            show: true, position: 'right', fontSize: 10,
            color: '#475569',
            formatter: (p) => p.name.length > 8 ? p.name.slice(0, 8) + '…' : p.name,
          },
          edgeSymbol: ['none', 'arrow'],
          edgeSymbolSize: 6,
          lineStyle: { color: '#cbd5e1', width: 1, curveness: 0.08 },
          data: nodes,
          links: validLinks,
          emphasis: { focus: 'adjacency', lineStyle: { width: 2, color: '#2f6fed' } },
        }],
      });
    }

    function renderDataCharts() {
      const pieEl = document.getElementById('chartPie');
      if (pieEl && result.value) {
        disposeChart('pie');
        const chart = echarts.init(pieEl);
        charts.pie = chart;
        const mods = result.value.diagnosis.modules;
        chart.setOption({
          tooltip: { trigger: 'item', formatter: '{b}: {c} 学分 ({d}%)' },
          legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
          series: [{
            type: 'pie', radius: ['42%', '68%'], center: ['50%', '44%'],
            itemStyle: { borderColor: '#fff', borderWidth: 2 },
            label: { fontSize: 11, formatter: '{b}\n{c}' },
            data: mods.map(m => ({ name: m.module, value: m.earned })),
          }],
        });
      }

      const histEl = document.getElementById('chartHist');
      if (histEl && transcript.value.length) {
        disposeChart('hist');
        const chart = echarts.init(histEl);
        charts.hist = chart;
        const buckets = { '60以下': 0, '60-69': 0, '70-79': 0, '80-89': 0, '90+': 0 };
        transcript.value.forEach(t => {
          const s = t.score;
          if (s < 60) buckets['60以下']++;
          else if (s < 70) buckets['60-69']++;
          else if (s < 80) buckets['70-79']++;
          else if (s < 90) buckets['80-89']++;
          else buckets['90+']++;
        });
        chart.setOption({
          tooltip: { trigger: 'axis' },
          grid: { left: 44, right: 20, top: 20, bottom: 40 },
          xAxis: { type: 'category', data: Object.keys(buckets), axisLabel: { fontSize: 11 } },
          yAxis: { type: 'value', axisLabel: { fontSize: 11 }, splitLine: { lineStyle: { color: '#f1f5f9' } } },
          series: [{
            type: 'bar', barWidth: '52%',
            itemStyle: {
              color: (p) => p.name === '60以下' ? '#dc2626' : '#2f6fed',
              borderRadius: [4, 4, 0, 0],
            },
            data: Object.values(buckets),
          }],
        });
      }
    }

    // ---------------- 知识库 ----------------
    const docs = ref([]);
    const searchQuery = ref('');
    const searchResults = ref([]);
    const searching = ref(false);
    const searched = ref(false);
    const activeDoc = ref(null);
    const activeDocChunks = ref([]);

    async function loadDocs() {
      const d = await API.docs();
      docs.value = d.items || [];
    }

    async function doSearch() {
      if (!searchQuery.value.trim()) return;
      searching.value = true;
      searched.value = true;
      try {
        const d = await API.search(searchQuery.value);
        searchResults.value = d.items || [];
      } catch (e) {
        showToast('检索失败', 'error');
      } finally {
        searching.value = false;
      }
    }

    async function viewDoc(title) {
      activeDoc.value = title;
      const d = await API.docChunks(title);
      activeDocChunks.value = d.chunks || [];
    }

    // ---------------- 数据看板 ----------------
    const students = ref([]);
    const courses = ref([]);
    const transcript = ref([]);
    const courseQuery = ref('');
    const courseModule = ref('');

    const modules = computed(() => {
      const s = new Set(courses.value.map(c => c.module));
      return Array.from(s);
    });

    const filteredCourses = computed(() => {
      let list = courses.value;
      if (courseModule.value) list = list.filter(c => c.module === courseModule.value);
      if (courseQuery.value.trim()) {
        const q = courseQuery.value.trim().toLowerCase();
        list = list.filter(c =>
          c.name.toLowerCase().includes(q) || c.course_id.toLowerCase().includes(q));
      }
      return list;
    });

    async function loadStudents() {
      const d = await API.students();
      students.value = d.items || [];
    }

    async function loadCourses() {
      const d = await API.courses();
      courses.value = d.items || [];
    }

    async function loadTranscript() {
      const d = await API.studentDetail(studentId.value);
      transcript.value = d.transcript || [];
    }

    async function switchStudent(sid) {
      studentId.value = sid;
      result.value = null;
      await loadTranscript();
      await regenerate();
      showToast('已切换学生', 'success');
    }

    // ---------------- 咨询 ----------------
    const messages = ref([]);
    const question = ref('');
    const thinking = ref(false);
    const chatBox = ref(null);

    const quickQuestions = [
      '为什么这样排课',
      '如果数据结构挂了怎么办',
      '我考研需要补什么',
      '我还差多少学分',
      '选课怎么搭配难度',
    ];

    async function ask(q) {
      const text = (q || question.value || '').trim();
      if (!text || thinking.value) return;
      messages.value.push({ role: 'user', content: text });
      question.value = '';
      thinking.value = true;
      scrollChat();
      try {
        const d = await API.chat(studentId.value, text);
        messages.value.push({ role: 'ai', content: d.answer || '（无回复）' });
      } catch (e) {
        messages.value.push({ role: 'ai', content: '抱歉，请求失败：' + e.message });
      } finally {
        thinking.value = false;
        scrollChat();
      }
    }

    function scrollChat() {
      nextTick(() => {
        if (chatBox.value) chatBox.value.scrollTop = chatBox.value.scrollHeight;
      });
    }

    // ---------------- 导出 ----------------
    function exportCsv() {
      if (!result.value) return;
      const rows = [['学期', '课程代码', '课程名', '学分', '模块', '难度', '安排理由']];
      result.value.plan.semesters.forEach(s => {
        s.courses.forEach(c => {
          rows.push([s.semester, c.course_id, c.name, c.credits, c.module,
            c.difficulty, (c.reason || '').replace(/,/g, '，')]);
        });
      });
      const csv = '\uFEFF' + rows.map(r => r.join(',')).join('\n');
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `修读计划_${result.value.profile.name}.csv`;
      a.click();
      URL.revokeObjectURL(a.href);
      showToast('已导出 CSV', 'success');
    }

    // ---------------- 初始化 ----------------
    onMounted(async () => {
      // 读取 hash 路由
      const hash = window.location.hash.replace('#/', '');
      if (titles[hash]) route.value = hash;

      try {
        const h = await API.health();
        mode.value = h.mode;
        version.value = h.version;
      } catch (e) { /* 忽略 */ }

      await Promise.all([loadStudents(), loadCourses(), loadDocs()]);
      await loadTranscript();
      await regenerate();

      if (route.value === 'plan') nextTick(renderPlanCharts);
      if (route.value === 'data') nextTick(renderDataCharts);

      // 窗口尺寸变化时重绘
      window.addEventListener('resize', () => {
        Object.values(charts).forEach(c => c.resize());
      });
    });

    watch(route, (r) => {
      nextTick(() => {
        if (r === 'plan') renderPlanCharts();
        if (r === 'data') { loadTranscript().then(renderDataCharts); }
      });
    });

    // ---------------- 可行性判定 ----------------
    function feasLabel(status) {
      const map = {
        FEASIBLE: '完全可行',
        INFEASIBLE: '已证明不可行',
        PARTIAL: '部分可行',
        UNKNOWN: '未判定',
      };
      return map[status] || status;
    }

    function feasTagClass(status) {
      const map = {
        FEASIBLE: 'tag-green',
        INFEASIBLE: 'tag-red',
        PARTIAL: 'tag-amber',
        UNKNOWN: 'tag-gray',
      };
      return map[status] || 'tag-gray';
    }

    return {
      route, version, mode, navItems, currentTitle, go,
      result, loading, agents, regenerate, progressPct,
      nodeState, nodeDuration, nodeSummary, isConnectorActive,
      docs, searchQuery, searchResults, searching, searched,
      doSearch, viewDoc, activeDoc, activeDocChunks,
      students, courses, transcript, courseQuery, courseModule,
      modules, filteredCourses, switchStudent,
      messages, question, thinking, chatBox, quickQuestions, ask,
      exportCsv, toast, feasLabel, feasTagClass,
    };
  },
}).mount('#app');

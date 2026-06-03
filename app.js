const days = ["Mon", "Tue", "Wed", "Thu", "Fri"];
const dayLabels = { Mon: "週一", Tue: "週二", Wed: "週三", Thu: "週四", Fri: "週五" };
const categoryLabels = {
  basic_science: "基礎科學",
  major_required: "系所必修",
  program_elective: "系所選修",
  general_domain: "通識領域",
  general_basic: "基本素養",
  english: "英文",
  foreign_language: "外文",
  pe: "體育"
};

let courses = [];
let requirements = {};
let officialTimetable = [];
let professorReviews = [];

// 所有排課狀態集中管理
const scheduleState = {
  grade: 1,
  semester: "1",
  academicYear: "115",
  targetCredits: 18,
  preference: "balanced",
  avoidTimes: new Set(),
  avoidExamHeavy: false,
  avoidHomeworkHeavy: false,
  avoidGroupWork: false,
  requireEvidence: false,
  englishMode: "normal",
  pePreference: "any",
  campus: "any",
  diverseMode: true,
  department: "",
  preferDays: [],   // 偏好排課的星期，例如 ["Mon","Tue"]
};

const chatMessages = []; // {role: "ai"|"user", text: string}

// ── Boot ──────────────────────────────────────────────────────────────

// 各系所 JSON 檔，在 data/ 下放對應檔案後加到這裡
const DEPT_COURSE_FILES = [
  "data/courses_cs_115_1.json",
  // 範例：執行 python3 scripts/fetch_dept.py --dept 電機工程學系 後將路徑加入
  // "data/courses_電機工程學系_115_1.json",
  // "data/courses_機械工程學系_115_1.json",
];

async function loadJson(url) {
  try {
    const r = await fetch(url);
    if (!r.ok) return [];
    return await r.json();
  } catch { return []; }
}

async function boot() {
  const [courseRes, reqRes, fall114Res, spring114Res, reviewRes, crawled115Res, ...deptRess] =
    await Promise.all([
      fetch("data/courses.json"),
      fetch("data/requirements.json"),
      fetch("data/official_cs_1141.json"),
      fetch("data/official_cs_1142.json"),
      fetch("data/professor_reviews.json"),
      loadJson("data/courses_115_1.json"),
      ...DEPT_COURSE_FILES.map(f => loadJson(f))
    ]);

  courses       = await courseRes.json();
  requirements  = await reqRes.json();
  officialTimetable = [...(await fall114Res.json()), ...(await spring114Res.json())];
  professorReviews  = await reviewRes.json();
  const crawled115  = crawled115Res;

  // 各系所官方課程（CS + 未來其他系所）
  const deptCourses = deptRess.flat();

  courses = enrichCoursesWithOfficialTimetable(courses, officialTimetable, professorReviews);

  const existingIds = new Set(courses.map(c => c.name + c.teacher));

  // 系所官方課程
  const freshDept = deptCourses
    .filter(c => c.time?.length > 0)
    .filter(c => !existingIds.has(c.name + c.teacher))
    .map(c => ({ ...c, professor_review: null }));
  freshDept.forEach(c => existingIds.add(c.name + c.teacher));

  // 全校通識/語言/體育/跨域（115-1 爬蟲資料）
  const fresh115 = crawled115
    .filter(c => c.time?.length > 0)
    .filter(c => !existingIds.has(c.name + c.teacher))
    .map(c => ({ ...c, professor_review: null }));

  courses = [...courses, ...freshDept, ...fresh115];

  // 補配 professor_review 給所有課程
  courses = courses.map(c => {
    if (c.professor_review) return c;
    const review = findProfessorReview(c, professorReviews);
    return review ? { ...c, professor_review: review } : c;
  });

  initChat();
  generateSchedule();
}

// ── Chat ──────────────────────────────────────────────────────────────

function initChat() {
  document.querySelector("#chatSend").addEventListener("click", sendChatMessage);
  document.querySelector("#chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendChatMessage();
    }
  });
  addChatMessage("ai", "你好！請告訴我你的系所、年級、學期和修課需求，我幫你安排專屬課表。\n例如：「我是電機系大二上，想修 18 學分，不想太累，通識想選有趣的」");
}

function addChatMessage(role, text) {
  chatMessages.push({ role, text });
  const container = document.querySelector("#chatHistory");

  const bubble = document.createElement("div");
  bubble.className = `chat-bubble chat-${role}`;
  bubble.textContent = text;
  container.appendChild(bubble);

  if (role === "ai") {
    const chips = stateChips();
    if (chips) {
      const bar = document.createElement("div");
      bar.className = "state-chips";
      bar.innerHTML = chips;
      container.appendChild(bar);
    }
  }

  container.scrollTop = container.scrollHeight;
}

function showTyping() {
  const container = document.querySelector("#chatHistory");
  const el = document.createElement("div");
  el.className = "chat-bubble chat-ai chat-typing";
  el.innerHTML = '<span></span><span></span><span></span>';
  el.id = "typingIndicator";
  container.appendChild(el);
  container.scrollTop = container.scrollHeight;
}

function hideTyping() {
  document.querySelector("#typingIndicator")?.remove();
}

function stateChips() {
  const semLabel = scheduleState.semester === "1" ? "上" : "下";
  const prefLabel = { balanced: "平衡", sweet: "甜", cool: "涼", hard: "硬" }[scheduleState.preference];
  const deptShort = scheduleState.department
    ? scheduleState.department.replace("學系","系").replace("學院","院").replace("工程","工").slice(0, 6)
    : null;
  return [
    deptShort,
    `${scheduleState.academicYear}學年`,
    `大${scheduleState.grade}年${semLabel}`,
    `${scheduleState.targetCredits}學分`,
    prefLabel,
    scheduleState.diverseMode ? "多樣推薦" : null
  ].filter(Boolean).map(t => `<span class="chip">${t}</span>`).join("");
}

async function sendChatMessage() {
  const input = document.querySelector("#chatInput");
  const text = input.value.trim();
  if (!text) return;

  input.value = "";
  input.style.height = "auto";
  addChatMessage("user", text);

  const apiKey = document.querySelector("#geminiApiKey").value.trim() || DEFAULT_API_KEY;
  showTyping();

  try {
    if (apiKey) {
      const result = await callGeminiForScheduling(text, apiKey);
      hideTyping();
      applyGeminiParams(result.params || {});
      generateSchedule();
      addChatMessage("ai", result.reply || "課表已更新。");
    } else {
      parseWithRegex(text);
      hideTyping();
      generateSchedule();
      addChatMessage("ai", "（未填 API Key，使用關鍵字解析）課表已更新。如需更精準的 AI 推薦請填入 Gemini API Key。");
    }
  } catch (err) {
    hideTyping();
    parseWithRegex(text);
    generateSchedule();
    addChatMessage("ai", `AI 解析失敗（${err.message}），已改用關鍵字解析。`);
  }
}

// ── Gemini ────────────────────────────────────────────────────────────

const DEFAULT_API_KEY = "AQ.Ab8RN6KUiQMAJpIleU9DyjIZztoWUWiH4qTWLC_zirUFF1K9yw";

async function callGemini(prompt, apiKey, retries = 2) {
  const key = apiKey || document.querySelector("#geminiApiKey").value.trim() || DEFAULT_API_KEY;
  if (!key) return null;
  for (let attempt = 0; attempt <= retries; attempt++) {
    if (attempt > 0) await new Promise(r => setTimeout(r, 1500 * attempt));
    const res = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${key}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          contents: [{ parts: [{ text: prompt }] }],
          generationConfig: { temperature: 0.3 }
        })
      }
    );
    if (res.ok) {
      const data = await res.json();
      return data.candidates?.[0]?.content?.parts?.[0]?.text || null;
    }
    const err = await res.json().catch(() => ({}));
    const msg = err?.error?.message || `HTTP ${res.status}`;
    if (attempt === retries) throw new Error(msg);
  }
}

async function callGeminiForScheduling(userText, apiKey) {
  const history = chatMessages.slice(-8).map(m =>
    `${m.role === "user" ? "學生" : "AI"}：${m.text}`
  ).join("\n");

  const currentState = `目前狀態：${scheduleState.department || "系所未知"}，大${scheduleState.grade}年${scheduleState.semester === "1" ? "上" : "下"}，${scheduleState.academicYear}學年，目標${scheduleState.targetCredits}學分，口味:${scheduleState.preference}，本系最低學分:${scheduleState.minDeptCredits ?? 0}`;

  const prompt = `你是 NYCU AI 排課助理，服務全校所有科系的學生。根據對話更新排課參數，回傳純 JSON（不加 markdown）。

${currentState}

對話紀錄：
${history}

學生最新訊息：「${userText}」

回傳格式：
{
  "reply": "給學生的繁體中文回覆（1-2句，說明做了什麼調整）",
  "params": {
    "grade": 1到4的整數,
    "semester": "1"或"2",
    "academicYear": "115"或"114",
    "targetCredits": 學分數整數,
    "preference": "balanced"或"sweet"或"cool"或"hard",
    "avoidTimes": ["Mon-5","Fri-5",...] 要避開的時段,
    "avoidExamHeavy": true或false,
    "avoidHomeworkHeavy": true或false,
    "avoidGroupWork": true或false,
    "englishMode": "normal"或"credited"或"exempt",
    "diverseMode": true或false,
    "department": "系所全名，例如：電機工程學系、資訊工程學系（若學生沒提到則省略）",
    "minDeptCredits": 學生要求本系課程的最低學分數整數（沒提到則省略）,
    "preferDays": ["Mon","Tue",...] 學生希望多排課的星期（沒提到則省略）
  }
}

規則：
- 只回傳需要改變的 params 欄位，不需要的欄位省略
- 下午時段是節次5-9，"避開週五下午"=["Fri-5","Fri-6","Fri-7","Fri-8","Fri-9"]
- 甜/涼→sweet/cool，硬→hard，平衡→balanced
- 若學生說"清掉避開時段"則回傳 avoidTimes:[]
- "至少12學分本系課"→ minDeptCredits:12，totalCredits維持原值
- 星期對照：週一/禮拜一→Mon 週二/禮拜二→Tue 週三/禮拜三→Wed 週四/禮拜四→Thu 週五/禮拜五→Fri
- "禮拜一多排/希望週一有課"→ preferDays:["Mon"]`;

  const raw = await callGemini(prompt, apiKey);
  if (!raw) throw new Error("無回應");

  const jsonText = raw.replace(/```json\s*/gi, "").replace(/```\s*/g, "").trim();
  return JSON.parse(jsonText);
}

function applyGeminiParams(params) {
  if (!params) return;
  if (params.grade !== undefined) scheduleState.grade = Number(params.grade);
  if (params.semester !== undefined) scheduleState.semester = String(params.semester);
  if (params.academicYear !== undefined) scheduleState.academicYear = String(params.academicYear);
  if (params.targetCredits !== undefined) scheduleState.targetCredits = Number(params.targetCredits);
  if (params.preference !== undefined) scheduleState.preference = params.preference;
  if (params.avoidExamHeavy !== undefined) scheduleState.avoidExamHeavy = Boolean(params.avoidExamHeavy);
  if (params.avoidHomeworkHeavy !== undefined) scheduleState.avoidHomeworkHeavy = Boolean(params.avoidHomeworkHeavy);
  if (params.avoidGroupWork !== undefined) scheduleState.avoidGroupWork = Boolean(params.avoidGroupWork);
  if (params.requireEvidence !== undefined) scheduleState.requireEvidence = Boolean(params.requireEvidence);
  if (params.englishMode !== undefined) scheduleState.englishMode = params.englishMode;
  if (params.diverseMode !== undefined) scheduleState.diverseMode = Boolean(params.diverseMode);
  if (params.department !== undefined && params.department) scheduleState.department = String(params.department);
  if (params.minDeptCredits !== undefined) scheduleState.minDeptCredits = Number(params.minDeptCredits);
  if (Array.isArray(params.preferDays)) scheduleState.preferDays = params.preferDays;
  if (Array.isArray(params.avoidTimes)) {
    scheduleState.avoidTimes = new Set(params.avoidTimes);
  }
}

function parseWithRegex(text) {
  const target = text.match(/(\d{1,2})\s*學分/);
  if (target) scheduleState.targetCredits = Number(target[1]);

  const gradeMap = [["大一", 1], ["一年級", 1], ["大二", 2], ["二年級", 2], ["大三", 3], ["三年級", 3], ["大四", 4], ["四年級", 4]];
  const grade = gradeMap.find(([word]) => text.includes(word));
  if (grade) scheduleState.grade = grade[1];
  if (text.includes("上")) scheduleState.semester = "1";
  if (text.includes("下")) scheduleState.semester = "2";

  const prefMap = [["甜", "sweet"], ["涼", "cool"], ["硬", "hard"]];
  const pref = prefMap.find(([word]) => text.includes(word));
  if (pref) scheduleState.preference = pref[1];

  if (/(少考|考試少|不要考)/.test(text)) scheduleState.avoidExamHeavy = true;
  if (/(少作業|作業少|不要作業)/i.test(text)) scheduleState.avoidHomeworkHeavy = true;
  if (/(不要分組|不想分組)/.test(text)) scheduleState.avoidGroupWork = true;

  const dayWords = [
    [["週一","禮拜一","星期一"], "Mon"],
    [["週二","禮拜二","星期二"], "Tue"],
    [["週三","禮拜三","星期三"], "Wed"],
    [["週四","禮拜四","星期四"], "Thu"],
    [["週五","禮拜五","星期五"], "Fri"],
  ];
  dayWords.forEach(([words, day]) => {
    if (words.some(w => text.includes(w))) {
      if (text.includes("避開")) {
        [1,2,3,4,5,6,7,8,9].forEach(p => scheduleState.avoidTimes.add(`${day}-${p}`));
      }
      if (/多排|希望.*有課|排多|集中/.test(text)) {
        if (!scheduleState.preferDays.includes(day)) scheduleState.preferDays.push(day);
      }
    }
  });
  if (text.includes("下午") && text.includes("避開")) {
    days.forEach(day => [5, 6, 7, 8, 9].forEach(p => scheduleState.avoidTimes.add(`${day}-${p}`)));
  }
}

// ── Schedule ──────────────────────────────────────────────────────────

function generateSchedule() {
  const { targetCredits, campus, academicYear, semester, grade,
          englishMode, pePreference, diverseMode, avoidTimes,
          avoidExamHeavy, avoidHomeworkHeavy, avoidGroupWork, requireEvidence,
          minDeptCredits = 0 } = scheduleState;

  const selected = [];
  const occupied = new Set();
  const loadPreferences = { avoidExamHeavy, avoidHomeworkHeavy, avoidGroupWork, requireEvidence };
  const creditedEnglish = englishMode === "credited" ? 4 : 0;

  const candidates = courses
    .filter(c => c.academic_year === academicYear && c.semester === semester)
    .filter(c => campus === "any" || c.campus === campus)
    .filter(c => c.recommended_grade <= grade + 1)
    .filter(c => !c.freshman_only || grade === 1)
    .filter(c => {
      if (c.category === "english" && englishMode !== "normal") return false;
      if (c.category === "pe" && grade !== 1) return false;
      if (c.category === "pe" && pePreference !== "any") {
        return c.tags.includes(pePreference) || c.name.includes(pePreference);
      }
      return true;
    })
    .filter(c => !requireEvidence || hasEvidence(c))
    .filter(c => !avoidGroupWork || courseAssessment(c).groupWork !== "需要分組")
    .filter(c => !c.time.some(slot => avoidTimes.has(slot)));

  const planKey = `${grade}-${semester}`;
  const plannedNames = requirements.semester_plan?.[planKey] || [];
  plannedNames.forEach(name => tryAdd(candidates.find(c => c.name === name), selected, occupied));

  if (englishMode === "normal" && grade === 1) {
    tryAdd(candidates.find(c => c.category === "english"), selected, occupied);
  } else if (englishMode === "exempt") {
    tryAdd(candidates.find(c => c.category === "foreign_language"), selected, occupied);
  }
  tryAdd(candidates.find(c => c.category === "pe"), selected, occupied);

  // 先補滿本系課最低學分要求
  if (minDeptCredits > 0 && scheduleState.department) {
    const deptCandidates = candidates
      .filter(c => c.department === scheduleState.department && ["major_required","program_elective"].includes(c.category))
      .sort((a, b) => scoreCourse(b, grade, semester, loadPreferences) - scoreCourse(a, grade, semester, loadPreferences));
    for (const c of deptCandidates) {
      const deptCredits = selected.filter(x => x.department === scheduleState.department).reduce((s, x) => s + x.credits, 0);
      if (deptCredits >= minDeptCredits) break;
      tryAdd(c, selected, occupied);
    }
  }

  if (diverseMode) {
    diverseSelect(candidates, selected, occupied, targetCredits, creditedEnglish, grade, semester, loadPreferences);
  } else {
    const sorted = [...candidates].sort((a, b) =>
      scoreCourse(b, grade, semester, loadPreferences) - scoreCourse(a, grade, semester, loadPreferences)
    );
    sorted.forEach(c => {
      const total = selected.reduce((s, x) => s + x.credits, creditedEnglish);
      if (total < targetCredits) tryAdd(c, selected, occupied);
    });
  }

  const ctx = { academicYear, semester, grade };
  render(selected, englishMode, targetCredits, ctx);
  generateAIExplanation(selected, ctx);
}

function diverseSelect(candidates, selected, occupied, targetCredits, creditedEnglish, grade, semester, loadPreferences) {
  const pool = candidates.filter(c =>
    !selected.some(s => s.id === c.id) && !c.time.some(slot => occupied.has(slot))
  );
  const catCounts = {};
  const deptCounts = {};
  selected.forEach(c => {
    catCounts[c.category] = (catCounts[c.category] || 0) + 1;
    deptCounts[c.department] = (deptCounts[c.department] || 0) + 1;
  });

  const remaining = [...pool];
  while (remaining.length > 0) {
    const total = selected.reduce((s, c) => s + c.credits, creditedEnglish);
    if (total >= targetCredits) break;

    const scored = remaining
      .map(c => ({
        course: c,
        score: scoreCourse(c, grade, semester, loadPreferences)
          - (catCounts[c.category] || 0) * 14
          - (deptCounts[c.department] || 0) * 8
      }))
      .sort((a, b) => b.score - a.score);

    const best = scored[0].course;
    remaining.splice(remaining.indexOf(best), 1);

    if (tryAdd(best, selected, occupied)) {
      catCounts[best.category] = (catCounts[best.category] || 0) + 1;
      deptCounts[best.department] = (deptCounts[best.department] || 0) + 1;
    }
  }
}

function tryAdd(course, selected, occupied) {
  if (!course) return false;
  if (selected.some(c => c.id === course.id)) return false;
  if (selected.some(c => c.name === course.name && c.category === course.category)) return false;
  if (course.time.some(slot => occupied.has(slot))) return false;
  selected.push(course);
  course.time.forEach(slot => occupied.add(slot));
  return true;
}

// ── AI Explanation ────────────────────────────────────────────────────

async function generateAIExplanation(selected, context) {
  const section = document.querySelector("#aiExplanationSection");
  const statusEl = document.querySelector("#aiExplanationStatus");
  const contentEl = document.querySelector("#aiExplanation");

  const apiKey = document.querySelector("#geminiApiKey").value.trim();
  if (!apiKey || !selected.length) { section.style.display = "none"; return; }

  section.style.display = "";
  statusEl.textContent = "Gemini 分析中…";
  contentEl.textContent = "";

  const semesterLabel = context.semester === "1" ? "上學期" : "下學期";
  const courseList = selected.map(c => {
    const m = mergeCourseWithProfessorReview(c);
    return `- ${m.name}（${m.teacher}，${m.credits}學分，甜度${m.sweetness}/難度${m.difficulty}）`;
  }).join("\n");

  const deptStr = scheduleState.department ? `（${scheduleState.department}）` : "";
  const prompt = `你是 NYCU AI 排課助理。以下是為大${context.grade}年級${semesterLabel}${deptStr}推薦的課表：

${courseList}

請用繁體中文，2-3段簡短說明：課表整體特色、值得注意的搭配、一句修課建議。不要加標題或 markdown。`;

  try {
    const result = await callGemini(prompt);
    if (result) { contentEl.textContent = result.trim(); statusEl.textContent = "由 Gemini 生成"; }
    else section.style.display = "none";
  } catch (err) {
    statusEl.textContent = `Gemini 錯誤：${err.message}`;
  }
}

// ── Scoring ───────────────────────────────────────────────────────────

function scoreCourse(course, grade, semester, loadPreferences = {}) {
  course = mergeCourseWithProfessorReview(course);
  let score = 0;
  if (course.recommended_grade === grade) score += 34;
  if (course.recommended_grade === grade + 1) score += 10;

  const userDept = scheduleState.department;
  const isMyDept = userDept && (
    course.department === userDept ||
    course.department.includes(userDept.slice(0, 4))
  );
  const isGeneral = ["general_domain", "general_basic", "english", "foreign_language", "pe"].includes(course.category);

  if (userDept) {
    // 有設定系所：優先本系課，通識/語言/體育正常，其他系必修降權
    if (isMyDept) {
      if (course.category === "major_required") score += 55;
      else if (course.category === "program_elective") score += 35;
      else score += 15;
    } else if (isGeneral) {
      score += 12;
    } else {
      score -= 10; // 其他系的必修/選修，排在後面
    }
  } else {
    // 未設定系所：通用平衡邏輯
    if (course.category === "major_required") score += 30;
    if (course.category === "program_elective") score += 20;
    if (isGeneral) score += 15;
  }

  if (requirements.semester_plan?.[`${grade}-${semester}`]?.includes(course.name)) score += 36;

  const pref = scheduleState.preference;
  if (pref === "sweet") score += course.sweetness * 8 - course.difficulty * 2;
  if (pref === "cool") score += course.coolness * 8 - course.workload * 3;
  if (pref === "hard") score += course.difficulty * 8 + course.workload * 4;
  if (pref === "balanced") score += course.sweetness + course.coolness - Math.abs(course.difficulty - 3);
  if (course.tags.includes("推薦")) score += 5;
  if (hasEvidence(course)) score += 4;
  if (course.professor_review?.recommendation === "推薦") score += 20;
  if (course.professor_review?.recommendation === "偏甜涼" && (pref === "sweet" || pref === "cool")) score += 18;

  const assessment = courseAssessment(course);
  if (loadPreferences.avoidExamHeavy && assessment.examLoad === "考試多") score -= 18;
  if (loadPreferences.avoidExamHeavy && assessment.examLoad === "考試少") score += 8;
  if (loadPreferences.avoidHomeworkHeavy && assessment.homeworkLoad === "作業多") score -= 18;
  if (loadPreferences.avoidHomeworkHeavy && assessment.homeworkLoad === "作業少") score += 8;
  if (loadPreferences.avoidGroupWork && assessment.groupWork === "不需分組") score += 8;
  if (assessment.confidence === "低") score -= 3;
  if (scheduleState.preferDays.length > 0) {
    const slots = course.time || [];
    const hits = slots.filter(s => scheduleState.preferDays.includes(s.split("-")[0])).length;
    score += hits * 10;
  }
  return score;
}

// ── Enrich ────────────────────────────────────────────────────────────

function enrichCoursesWithOfficialTimetable(localCourses, officialCourses, reviews) {
  return localCourses.flatMap((course) => {
    const sections = officialCourses.filter(item =>
      item.academic_year === course.academic_year &&
      item.semester === course.semester &&
      normalizeCourseName(item.name) === normalizeCourseName(course.name)
    );
    if (!sections.length) {
      return [{ ...course, teacher: "官方課程時間表未對到", official_sections: [], official_time_text: "未匯入", professor_review: findProfessorReview(course, reviews), source: "未在官方課程時間表對到同名課程" }];
    }
    return sections.map(section => {
      const officialSlots = parseOfficialTime(section.time_and_room);
      const sc = { ...course, id: `${course.id}-${section.course_id}`, official_course_id: section.course_id, teacher: section.teacher || "官方未列教師", time: officialSlots.length ? officialSlots : course.time, official_sections: [section.course_id], official_time_text: section.time_and_room || "未排固定時段", source: `NYCU 課程時間表官方 API，班別 ${section.course_id}` };
      return { ...sc, professor_review: findProfessorReview(sc, reviews) };
    });
  });
}

function findProfessorReview(course, reviews) {
  return reviews.find(r =>
    normalizeCourseName(r.course_name) === normalizeCourseName(course.name) &&
    normalizeTeacherName(course.teacher).includes(normalizeTeacherName(r.teacher))
  ) || null;
}

function normalizeTeacherName(name) {
  return String(name || "").replace(/\s+/g, "").replace(/教授/g, "");
}

function mergeCourseWithProfessorReview(course) {
  if (!course.professor_review) return course;
  const r = course.professor_review;
  return { ...course, sweetness: Math.max(course.sweetness, r.sweetness || course.sweetness), coolness: Math.max(course.coolness, r.coolness || course.coolness), difficulty: r.difficulty || course.difficulty, workload: r.workload || course.workload };
}

function normalizeCourseName(name) {
  return String(name || "").replace(/\s+/g, "").replace(/[（）]/g, c => c === "（" ? "(" : ")");
}

function parseOfficialTime(value) {
  const dayMap = { M: "Mon", T: "Tue", W: "Wed", R: "Thu", F: "Fri" };
  const slots = [];
  String(value || "").split(",").forEach(part => {
    const timePart = part.split("-")[0] || "";
    const matches = timePart.matchAll(/([MTWRF])([0-9]+)/g);
    for (const m of matches) {
      const day = dayMap[m[1]];
      m[2].split("").forEach(p => { if (day && Number(p) >= 1 && Number(p) <= 9) slots.push(`${day}-${p}`); });
    }
  });
  return [...new Set(slots)];
}

// ── Render ────────────────────────────────────────────────────────────

function render(selected, englishMode, targetCredits, context) {
  const creditedEnglish = englishMode === "credited" ? 4 : 0;
  const credits = selected.reduce((s, c) => s + c.credits, creditedEnglish);
  const avgDifficulty = selected.length ? (selected.reduce((s, c) => s + c.difficulty, 0) / selected.length).toFixed(1) : "0.0";
  const avgSweetness = selected.length ? (selected.reduce((s, c) => s + c.sweetness, 0) / selected.length).toFixed(1) : "0.0";
  const evidenceCount = selected.filter(hasEvidence).length;
  const semesterLabel = context.semester === "1" ? "上學期" : "下學期";

  const deptLabel = scheduleState.department
    ? scheduleState.department.replace("學系","系").replace("工程","工")
    : "NYCU";
  document.querySelector("#summaryLine").textContent =
    `${context.academicYear} 學年${semesterLabel}，${deptLabel} ${context.grade} 年級，推薦 ${selected.length} 門課，合計 ${credits}/${targetCredits} 學分。`;

  document.querySelector("#stats").innerHTML = [
    stat("總學分", `${credits}`, `目標 ${targetCredits}`),
    stat("課程數", `${selected.length}`, "只看該學期開課"),
    stat("平均難度", avgDifficulty, "5 分最硬"),
    stat("甜涼指標", avgSweetness, "5 分最甜"),
    stat("評價依據", `${evidenceCount}/${selected.length}`, "心得或課綱")
  ].join("");

  document.querySelector("#courseCount").textContent = `${selected.length} 門`;
  const recEl = document.querySelector("#recommendations");
  recEl.innerHTML = selected.map(courseCard).join("");
  recEl.classList.remove("just-updated");
  void recEl.offsetWidth; // force reflow to re-trigger animation
  recEl.classList.add("just-updated");
  renderSchedule(selected);
  renderReviewPolicy();
  // 滾到推薦課程區讓使用者看到更新
  recEl.closest(".section-block")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function stat(label, value, note) {
  return `<div class="stat"><strong>${value}</strong><span>${label} · ${note}</span></div>`;
}

function courseCard(course) {
  course = mergeCourseWithProfessorReview(course);
  const time = course.time.map(formatTime).join("、");
  const assessment = courseAssessment(course);
  const sourceLabel = course.review_source || (course.syllabus?.available ? "課程綱要" : "示範推估");
  const syllabusLabel = course.syllabus?.available ? `課綱：${course.syllabus.title || "已找到"}` : "課綱：未找到";
  const officialTime = course.official_time_text && course.official_time_text !== "未匯入" ? course.official_time_text : time;
  const professorReviewHtml = professorReviewBlock(course.professor_review);
  return `
    <article class="course-card">
      <div class="course-title">
        <h3>${course.name}</h3>
        <span class="badge">${categoryLabels[course.category] || course.category}</span>
      </div>
      <div class="course-meta">
        <span>${course.credits} 學分</span>
        <span>${course.teacher}</span>
        <span>${course.campus}</span>
        <span>${officialTime}</span>
        <span>${course.recommended_grade} 年級建議</span>
      </div>

      <div aria-label="甜度 ${course.sweetness} 分">${meter(course.sweetness)}</div>
      <p class="review">${course.review}</p>
      ${professorReviewHtml}
      <p class="course-source">課表來源：${course.source}。評價來源：${sourceLabel}；${syllabusLabel}。${assessment.note}</p>
    </article>
  `;
}

function professorReviewBlock(review) {
  if (!review) return `
    <div class="professor-review missing">
      <span>尚無心得資料</span>
    </div>`;

  const tag = review.ai_generated
    ? `<span class="review-tag ai-tag">AI 推估</span>`
    : `<span class="review-tag real-tag">實際心得</span>`;

  const recClass = {
    "推薦": "rec-good", "偏甜涼": "rec-sweet", "偏難": "rec-hard", "普通": "rec-normal"
  }[review.recommendation] || "rec-normal";

  const links = (review.sources || []).map(s =>
    `<a class="review-link" href="${s.url}" target="_blank" rel="noreferrer">${s.name}</a>`
  ).join("");

  return `
    <div class="professor-review">
      <div class="review-header">
        <strong class="rec-badge ${recClass}">${review.recommendation}</strong>
        ${tag}
      </div>
      <p class="review-summary">${review.summary}</p>
      ${links ? `<div class="review-links">${links}</div>` : ""}
    </div>`;
}

function courseAssessment(course) {
  const text = `${course.review || ""} ${course.professor_review?.summary || ""} ${(course.tags || []).join(" ")} ${course.syllabus?.summary || ""}`.toLowerCase();
  const given = course.assessment || {};
  const examLoad = given.exam_load || inferLoad(text, ["期中", "期末", "考試", "quiz", "exam", "測驗"], ["無考試", "考試少"]);
  const homeworkLoad = given.homework_load || inferLoad(text, ["作業", "homework", "hw", "程式作業", "project", "專題"], ["作業少", "輕鬆"]);
  const groupWork = given.group_work || inferGroup(text);
  const evidence = hasEvidence(course);
  const unknowns = [examLoad, homeworkLoad, groupWork].filter(v => v === "未註記").length;
  return { examLoad, homeworkLoad, groupWork, confidence: evidence && unknowns <= 1 ? "中" : "低", note: evidence ? "若心得與課綱衝突，正式版會以最新課綱和多篇心得加權。" : "目前缺少公開心得或課綱，先用課名與課程類型推估。" };
}

function inferLoad(text, heavyWords, lightWords) {
  if (lightWords.some(w => text.includes(w.toLowerCase()))) return heavyWords.includes("考試") ? "考試少" : "作業少";
  const hits = heavyWords.filter(w => text.includes(w.toLowerCase())).length;
  if (hits >= 2) return heavyWords.includes("考試") ? "考試多" : "作業多";
  if (hits === 1) return heavyWords.includes("考試") ? "有考試" : "有作業";
  return "未註記";
}

function inferGroup(text) {
  if (/(不需分組|不用分組|個人)/.test(text)) return "不需分組";
  if (/(分組|group|team)/.test(text)) return "需要分組";
  return "未註記";
}

function hasEvidence(course) {
  return Boolean(course.professor_review) || course.review_source === "心得文章" || course.review_source === "課程綱要" || course.syllabus?.available === true;
}

function meter(value) {
  return `<div class="meter">${[1,2,3,4,5].map(i => `<span class="${i <= value ? "on" : ""}"></span>`).join("")}</div>`;
}

function getCourseOutlineUrl(course) {
  if (course.outline_url) return course.outline_url;
  const cosId = course.official_course_id || course.cos_id;
  if (cosId) return `https://timetable.nycu.edu.tw/?r=main/crsoutline&Acy=${course.academic_year}&Sem=${course.semester}&CrsNo=${cosId}&lang=zh-tw`;
  return null;
}

function renderSchedule(selected) {
  const map = new Map();
  selected.forEach(c => c.time.forEach(slot => map.set(slot, c)));
  const headers = [`<div class="cell header"></div>`, ...days.map(d => `<div class="cell header">${dayLabels[d]}</div>`)];
  const rows = [headers.join("")];
  [1,2,3,4,5,6,7,8,9].forEach(period => {
    rows.push(`<div class="cell period">${period}</div>`);
    days.forEach(day => {
      const course = map.get(`${day}-${period}`);
      if (course) {
        const url = getCourseOutlineUrl(course);
        const teacher = course.teacher ? `<span class="cell-teacher">${course.teacher.split("、")[0]}</span>` : "";
        const inner = url
          ? `<a href="${url}" target="_blank" rel="noreferrer">${course.name}${teacher}</a>`
          : `${course.name}${teacher}`;
        rows.push(`<div class="cell course">${inner}</div>`);
      } else {
        rows.push(`<div class="cell"></div>`);
      }
    });
  });
  document.querySelector("#scheduleGrid").innerHTML = rows.join("");
}

function renderReviewPolicy() {
  const policies = requirements.review_policy || [];
  document.querySelector("#reviewPolicy").innerHTML = policies.map(item => `
    <div class="policy-item"><strong>${item.title}</strong><span>${item.description}</span></div>
  `).join("");
}

function formatTime(slot) {
  const [day, period] = slot.split("-");
  return `${dayLabels[day]} ${period}`;
}

boot().catch(err => {
  document.body.innerHTML = `<pre>載入資料失敗：${err.message}</pre>`;
});

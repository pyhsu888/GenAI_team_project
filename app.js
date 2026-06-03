const days = ["Mon", "Tue", "Wed", "Thu", "Fri"];
const dayLabels = { Mon: "週一", Tue: "週二", Wed: "週三", Thu: "週四", Fri: "週五" };
const categoryLabels = {
  basic_science: "基礎科學",
  major_required: "資工必修",
  program_elective: "學程選修",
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
let preference = "balanced";

const state = {
  avoidTimes: new Set()
};

async function boot() {
  const [courseResponse, requirementResponse, officialFallResponse, officialSpringResponse, professorReviewResponse] = await Promise.all([
    fetch("data/courses.json"),
    fetch("data/requirements.json"),
    fetch("data/official_cs_1141.json"),
    fetch("data/official_cs_1142.json"),
    fetch("data/professor_reviews.json")
  ]);
  courses = await courseResponse.json();
  requirements = await requirementResponse.json();
  officialTimetable = [
    ...(await officialFallResponse.json()),
    ...(await officialSpringResponse.json())
  ];
  professorReviews = await professorReviewResponse.json();
  courses = enrichCoursesWithOfficialTimetable(courses, officialTimetable, professorReviews);
  initControls();
  generateSchedule();
}

function initControls() {
  const avoidTimes = document.querySelector("#avoidTimes");
  days.forEach((day) => {
    [1, 2, 3, 4, 5, 6, 7, 8, 9].forEach((period) => {
      const id = `${day}-${period}`;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "time-pill";
      button.dataset.time = id;
      button.textContent = `${dayLabels[day]} ${period}`;
      button.addEventListener("click", () => {
        button.classList.toggle("active");
        if (state.avoidTimes.has(id)) state.avoidTimes.delete(id);
        else state.avoidTimes.add(id);
      });
      avoidTimes.append(button);
    });
  });

  document.querySelectorAll("[data-preference]").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelectorAll("[data-preference]").forEach((item) => item.classList.remove("active"));
      button.classList.add("active");
      preference = button.dataset.preference;
    });
  });

  document.querySelector("#parsePrompt").addEventListener("click", parseNaturalPrompt);
  document.querySelector("#generate").addEventListener("click", generateSchedule);
}

async function callGemini(prompt) {
  const apiKey = document.querySelector("#geminiApiKey").value.trim();
  if (!apiKey) return null;
  const res = await fetch(
    `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${apiKey}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        contents: [{ parts: [{ text: prompt }] }],
        generationConfig: { temperature: 0.3 }
      })
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err?.error?.message || `HTTP ${res.status}`);
  }
  const data = await res.json();
  return data.candidates?.[0]?.content?.parts?.[0]?.text || null;
}

function applyParsedPreferences(parsed) {
  if (parsed.grade) document.querySelector("#grade").value = String(parsed.grade);
  if (parsed.semester) document.querySelector("#semester").value = String(parsed.semester);
  if (parsed.targetCredits) document.querySelector("#targetCredits").value = String(parsed.targetCredits);
  if (parsed.preference && ["sweet", "cool", "hard", "balanced"].includes(parsed.preference)) {
    preference = parsed.preference;
    document.querySelectorAll("[data-preference]").forEach((button) => {
      button.classList.toggle("active", button.dataset.preference === preference);
    });
  }
  if (parsed.avoidExamHeavy) document.querySelector("#avoidExamHeavy").checked = true;
  if (parsed.avoidHomeworkHeavy) document.querySelector("#avoidHomeworkHeavy").checked = true;
  if (parsed.avoidGroupWork) document.querySelector("#avoidGroupWork").checked = true;
  if (parsed.requireEvidence) document.querySelector("#requireSyllabus").checked = true;
  if (Array.isArray(parsed.avoidTimes)) parsed.avoidTimes.forEach((slot) => markAvoid(slot));
}

function parseWithRegex(text) {
  const target = text.match(/(\d{1,2})\s*學分/);
  if (target) document.querySelector("#targetCredits").value = target[1];

  const gradeMap = [["大一", "1"], ["一年級", "1"], ["大二", "2"], ["二年級", "2"], ["大三", "3"], ["三年級", "3"], ["大四", "4"], ["四年級", "4"]];
  const grade = gradeMap.find(([word]) => text.includes(word));
  if (grade) document.querySelector("#grade").value = grade[1];
  if (text.includes("上")) document.querySelector("#semester").value = "1";
  if (text.includes("下")) document.querySelector("#semester").value = "2";

  const preferenceMap = [["甜", "sweet"], ["涼", "cool"], ["硬", "hard"]];
  const found = preferenceMap.find(([word]) => text.includes(word));
  if (found) {
    preference = found[1];
    document.querySelectorAll("[data-preference]").forEach((button) => {
      button.classList.toggle("active", button.dataset.preference === preference);
    });
  }
  if (/(少考|考試少|不要考|不想考)/.test(text)) document.querySelector("#avoidExamHeavy").checked = true;
  if (/(少作業|作業少|不要作業|loading低|loading 少)/i.test(text)) document.querySelector("#avoidHomeworkHeavy").checked = true;
  if (/(不要分組|不想分組|個人作業|不分組)/.test(text)) document.querySelector("#avoidGroupWork").checked = true;
  if (/(要課綱|有課綱|有心得|不要未知)/.test(text)) document.querySelector("#requireSyllabus").checked = true;

  const dayWords = [
    ["週一", "Mon"], ["星期一", "Mon"],
    ["週二", "Tue"], ["星期二", "Tue"],
    ["週三", "Wed"], ["星期三", "Wed"],
    ["週四", "Thu"], ["星期四", "Thu"],
    ["週五", "Fri"], ["星期五", "Fri"]
  ];
  dayWords.forEach(([word, day]) => {
    if (text.includes(word) && text.includes("避開")) {
      [1, 2, 3, 4, 5, 6, 7, 8, 9].forEach((period) => markAvoid(`${day}-${period}`));
    }
  });
  if (text.includes("下午") && text.includes("避開")) {
    days.forEach((day) => [5, 6, 7, 8, 9].forEach((period) => markAvoid(`${day}-${period}`)));
  }
}

async function parseNaturalPrompt() {
  const text = document.querySelector("#naturalPrompt").value.trim();
  if (!text) return;

  const btn = document.querySelector("#parsePrompt");
  btn.disabled = true;
  btn.textContent = "解析中…";

  try {
    const apiKey = document.querySelector("#geminiApiKey").value.trim();
    if (apiKey) {
      const prompt = `從以下排課需求文字提取偏好，回傳純 JSON（不要 markdown code block），格式如下：
{
  "grade": 年級數字(1-4),
  "semester": "1"（上）或"2"（下）,
  "targetCredits": 目標學分數字,
  "preference": "sweet"甜/"cool"涼/"hard"硬/"balanced"平衡,
  "avoidExamHeavy": true/false,
  "avoidHomeworkHeavy": true/false,
  "avoidGroupWork": true/false,
  "requireEvidence": true/false,
  "avoidTimes": ["Mon-1","Fri-5",...] 避開的時段陣列，下午節次為5-9
}
未提到的欄位請不要包含在回傳 JSON 裡。

排課需求：「${text}」`;
      const raw = await callGemini(prompt);
      if (raw) {
        const jsonText = raw.replace(/```json\s*/gi, "").replace(/```\s*/g, "").trim();
        const parsed = JSON.parse(jsonText);
        applyParsedPreferences(parsed);
        btn.textContent = "AI 解析偏好";
        btn.disabled = false;
        generateSchedule();
        return;
      }
    }
  } catch (err) {
    console.warn("Gemini 解析失敗，改用關鍵字比對：", err.message);
  }

  parseWithRegex(text);
  btn.textContent = "AI 解析偏好";
  btn.disabled = false;
  generateSchedule();
}

async function generateAIExplanation(selected, context) {
  const section = document.querySelector("#aiExplanationSection");
  const statusEl = document.querySelector("#aiExplanationStatus");
  const contentEl = document.querySelector("#aiExplanation");

  const apiKey = document.querySelector("#geminiApiKey").value.trim();
  if (!apiKey || !selected.length) {
    section.style.display = "none";
    return;
  }

  section.style.display = "";
  statusEl.textContent = "Gemini 分析中…";
  contentEl.textContent = "";

  const semesterLabel = context.semester === "1" ? "上學期" : "下學期";
  const courseList = selected.map((c) => {
    const merged = mergeCourseWithProfessorReview(c);
    return `- ${merged.name}（${merged.teacher}，${merged.credits} 學分，甜度 ${merged.sweetness}/難度 ${merged.difficulty}）`;
  }).join("\n");

  const prompt = `你是 NYCU 資工系排課助理。以下是為一名大 ${context.grade} 年級、${semesterLabel}的學生推薦的課表：

${courseList}

請用繁體中文，以 2-3 段簡短說明：
1. 這份課表的整體特色與學習重點
2. 值得注意的課程搭配或建議
3. 一句話總結修課心態

請直接說明，不要加標題或 markdown 符號。`;

  try {
    const result = await callGemini(prompt);
    if (result) {
      contentEl.textContent = result.trim();
      statusEl.textContent = "由 Gemini 生成";
    } else {
      section.style.display = "none";
    }
  } catch (err) {
    statusEl.textContent = `Gemini 錯誤：${err.message}`;
    contentEl.textContent = "";
  }
}

function markAvoid(id) {
  state.avoidTimes.add(id);
  const button = document.querySelector(`[data-time="${id}"]`);
  if (button) button.classList.add("active");
}

function enrichCoursesWithOfficialTimetable(localCourses, officialCourses, reviews) {
  return localCourses.flatMap((course) => {
    const sections = officialCourses.filter((item) =>
      item.academic_year === course.academic_year &&
      item.semester === course.semester &&
      normalizeCourseName(item.name) === normalizeCourseName(course.name)
    );
    if (!sections.length) {
      const fallbackReview = findProfessorReview(course, reviews);
      return [{
        ...course,
        catalog_id: course.id,
        teacher: "官方課程時間表未對到",
        official_sections: [],
        official_time_text: "未匯入",
        professor_review: fallbackReview,
        source: "未在官方資工課程時間表對到同名課程，需人工確認課名或學期"
      }];
    }

    return sections.map((section) => {
      const officialSlots = parseOfficialTime(section.time_and_room);
      const sectionCourse = {
        ...course,
        catalog_id: course.id,
        id: `${course.id}-${section.course_id}`,
        official_course_id: section.course_id,
        teacher: section.teacher || "官方未列教師",
        time: officialSlots.length ? officialSlots : course.time,
        official_sections: [section.course_id],
        official_time_text: section.time_and_room || "未排固定時段",
        source: `NYCU 課程時間表官方 API，班別 ${section.course_id}`
      };
      return {
        ...sectionCourse,
        professor_review: findProfessorReview(sectionCourse, reviews)
      };
    });
  });
}

function findProfessorReview(course, reviews) {
  return reviews.find((review) =>
    normalizeCourseName(review.course_name) === normalizeCourseName(course.name) &&
    normalizeTeacherName(course.teacher).includes(normalizeTeacherName(review.teacher))
  ) || null;
}

function normalizeTeacherName(name) {
  return String(name || "").replace(/\s+/g, "").replace(/教授/g, "");
}

function mergeCourseWithProfessorReview(course) {
  if (!course.professor_review) return course;
  const review = course.professor_review;
  return {
    ...course,
    sweetness: Math.max(course.sweetness, review.sweetness || course.sweetness),
    coolness: Math.max(course.coolness, review.coolness || course.coolness),
    difficulty: review.difficulty || course.difficulty,
    workload: review.workload || course.workload
  };
}

function normalizeCourseName(name) {
  return String(name || "").replace(/\s+/g, "").replace(/[（）]/g, (char) => char === "（" ? "(" : ")");
}

function parseOfficialTime(value) {
  const dayMap = { M: "Mon", T: "Tue", W: "Wed", R: "Thu", F: "Fri" };
  const slots = [];
  String(value || "").split(",").forEach((part) => {
    const timePart = part.split("-")[0] || "";
    const matches = timePart.matchAll(/([MTWRF])([0-9]+)/g);
    for (const match of matches) {
      const day = dayMap[match[1]];
      match[2].split("").forEach((period) => {
        if (day && Number(period) >= 1 && Number(period) <= 9) slots.push(`${day}-${period}`);
      });
    }
  });
  return [...new Set(slots)];
}

function generateSchedule() {
  const targetCredits = Number(document.querySelector("#targetCredits").value);
  const campus = document.querySelector("#campus").value;
  const academicYear = document.querySelector("#academicYear").value;
  const semester = document.querySelector("#semester").value;
  const grade = Number(document.querySelector("#grade").value);
  const englishMode = document.querySelector("input[name='englishMode']:checked").value;
  const pePreference = document.querySelector("#pePreference").value;
  const selected = [];
  const occupied = new Set();
  const loadPreferences = getLoadPreferences();

  const candidates = courses
    .filter((course) => course.academic_year === academicYear && course.semester === semester)
    .filter((course) => campus === "any" || course.campus === campus)
    .filter((course) => course.recommended_grade <= grade + 1)
    .filter((course) => !course.freshman_only || grade === 1)
    .filter((course) => {
      if (course.category === "english" && englishMode !== "normal") return false;
      if (course.category === "pe" && grade !== 1) return false;
      if (course.category === "pe" && pePreference !== "any") {
        return course.tags.includes(pePreference) || course.name.includes(pePreference);
      }
      return true;
    })
    .filter((course) => !loadPreferences.requireEvidence || hasEvidence(course))
    .filter((course) => !loadPreferences.avoidGroupWork || courseAssessment(course).groupWork !== "需要分組")
    .filter((course) => !course.time.some((slot) => state.avoidTimes.has(slot)))
    .sort((a, b) => scoreCourse(b, grade, semester, loadPreferences) - scoreCourse(a, grade, semester, loadPreferences));

  const planKey = `${grade}-${semester}`;
  const plannedNames = requirements.semester_plan[planKey] || [];
  plannedNames.forEach((name) => tryAdd(candidates.find((course) => course.name === name), selected, occupied));

  if (englishMode === "normal" && grade === 1) {
    tryAdd(candidates.find((course) => course.category === "english"), selected, occupied);
  } else if (englishMode === "exempt") {
    tryAdd(candidates.find((course) => course.category === "foreign_language"), selected, occupied);
  }

  tryAdd(candidates.find((course) => course.category === "pe"), selected, occupied);

  candidates.forEach((course) => {
    const totalCredits = selected.reduce((sum, item) => sum + item.credits, englishMode === "credited" ? 4 : 0);
    if (totalCredits < targetCredits) tryAdd(course, selected, occupied);
  });

  const ctx = { academicYear, semester, grade };
  render(selected, englishMode, targetCredits, ctx);
  generateAIExplanation(selected, ctx);
}

function tryAdd(course, selected, occupied) {
  if (!course) return false;
  if (selected.some((item) => item.id === course.id)) return false;
  if (selected.some((item) => item.name === course.name && item.category === course.category)) return false;
  if (course.time.some((slot) => occupied.has(slot))) return false;
  selected.push(course);
  course.time.forEach((slot) => occupied.add(slot));
  return true;
}

function getLoadPreferences() {
  return {
    avoidExamHeavy: document.querySelector("#avoidExamHeavy").checked,
    avoidHomeworkHeavy: document.querySelector("#avoidHomeworkHeavy").checked,
    avoidGroupWork: document.querySelector("#avoidGroupWork").checked,
    requireEvidence: document.querySelector("#requireSyllabus").checked
  };
}

function hasEvidence(course) {
  return Boolean(course.professor_review) || course.review_source === "心得文章" || course.review_source === "課程綱要" || course.syllabus?.available === true;
}

function scoreCourse(course, grade, semester, loadPreferences = getLoadPreferences()) {
  course = mergeCourseWithProfessorReview(course);
  let score = 0;
  if (course.recommended_grade === grade) score += 34;
  if (course.recommended_grade === grade + 1) score += 10;
  if (course.category === "major_required" || course.category === "basic_science") score += 42;
  if (course.category === "program_elective") score += 24;
  if (course.category.startsWith("general")) score += 12;
  if (course.category === "english" || course.category === "foreign_language") score += 10;
  if (course.category === "pe") score += 8;
  if (requirements.semester_plan[`${grade}-${semester}`]?.includes(course.name)) score += 36;

  if (preference === "sweet") score += course.sweetness * 8 - course.difficulty * 2;
  if (preference === "cool") score += course.coolness * 8 - course.workload * 3;
  if (preference === "hard") score += course.difficulty * 8 + course.workload * 4;
  if (preference === "balanced") score += course.sweetness + course.coolness - Math.abs(course.difficulty - 3);
  if (course.tags.includes("推薦")) score += 5;
  if (hasEvidence(course)) score += 4;
  if (course.professor_review?.recommendation === "推薦") score += 20;
  if (course.professor_review?.recommendation === "偏甜涼" && (preference === "sweet" || preference === "cool")) score += 18;

  const assessment = courseAssessment(course);
  if (loadPreferences.avoidExamHeavy && assessment.examLoad === "考試多") score -= 18;
  if (loadPreferences.avoidExamHeavy && assessment.examLoad === "考試少") score += 8;
  if (loadPreferences.avoidHomeworkHeavy && assessment.homeworkLoad === "作業多") score -= 18;
  if (loadPreferences.avoidHomeworkHeavy && assessment.homeworkLoad === "作業少") score += 8;
  if (loadPreferences.avoidGroupWork && assessment.groupWork === "不需分組") score += 8;
  if (assessment.confidence === "低") score -= 3;
  return score;
}

function render(selected, englishMode, targetCredits, context) {
  const creditedEnglish = englishMode === "credited" ? 4 : 0;
  const credits = selected.reduce((sum, course) => sum + course.credits, creditedEnglish);
  const avgDifficulty = selected.length ? (selected.reduce((sum, course) => sum + course.difficulty, 0) / selected.length).toFixed(1) : "0.0";
  const avgSweetness = selected.length ? (selected.reduce((sum, course) => sum + course.sweetness, 0) / selected.length).toFixed(1) : "0.0";
  const evidenceCount = selected.filter(hasEvidence).length;
  const semesterLabel = context.semester === "1" ? "上學期" : "下學期";

  document.querySelector("#summaryLine").textContent =
    `114 學年${semesterLabel}，資工 ${context.grade} 年級，推薦 ${selected.length} 門課，合計 ${credits}/${targetCredits} 學分，${evidenceCount} 門有心得或課綱依據。`;

  document.querySelector("#stats").innerHTML = [
    stat("總學分", `${credits}`, `目標 ${targetCredits}`),
    stat("課程數", `${selected.length}`, "只看該學期開課"),
    stat("平均難度", avgDifficulty, "5 分最硬"),
    stat("甜涼指標", avgSweetness, "5 分最甜"),
    stat("評價依據", `${evidenceCount}/${selected.length}`, "心得或課綱")
  ].join("");

  document.querySelector("#courseCount").textContent = `${selected.length} 門`;
  document.querySelector("#recommendations").innerHTML = selected.map(courseCard).join("");
  renderSchedule(selected);
  renderReviewPolicy();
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
        <span class="badge">${categoryLabels[course.category]}</span>
      </div>
      <div class="course-meta">
        <span>${course.credits} 學分</span>
        <span>${course.teacher}</span>
        <span>${course.campus}</span>
        <span>${officialTime}</span>
        <span>${course.recommended_grade} 年級建議</span>
      </div>
      <div class="load-tags" aria-label="課程負擔">
        <span class="${assessment.examLoad === "未註記" ? "warn" : ""}">${assessment.examLoad}</span>
        <span class="${assessment.homeworkLoad === "未註記" ? "warn" : ""}">${assessment.homeworkLoad}</span>
        <span class="${assessment.groupWork === "未註記" ? "warn" : ""}">${assessment.groupWork}</span>
        <span>信心 ${assessment.confidence}</span>
      </div>
      <div aria-label="甜度 ${course.sweetness} 分">${meter(course.sweetness)}</div>
      <p class="review">${course.review}</p>
      ${professorReviewHtml}
      <p class="course-source">課表來源：${course.source}。評價來源：${sourceLabel}；${syllabusLabel}。${assessment.note}</p>
    </article>
  `;
}

function professorReviewBlock(review) {
  if (!review) return `<p class="professor-review missing">尚未對到此教授的公開心得；可用課綱與課程類型暫估。</p>`;
  const links = review.sources.map((source) => `<a href="${source.url}" target="_blank" rel="noreferrer">${source.name}</a>`).join("、");
  return `
    <div class="professor-review">
      <strong>教授心得：${review.recommendation}</strong>
      <p>${review.summary}</p>
      <p>${links}</p>
    </div>
  `;
}

function courseAssessment(course) {
  const text = `${course.review || ""} ${course.professor_review?.summary || ""} ${(course.tags || []).join(" ")} ${course.syllabus?.summary || ""}`.toLowerCase();
  const given = course.assessment || {};
  const examLoad = given.exam_load || inferLoad(text, ["期中", "期末", "考試", "quiz", "exam", "測驗"], ["無考試", "考試少"]);
  const homeworkLoad = given.homework_load || inferLoad(text, ["作業", "homework", "hw", "程式作業", "project", "專題"], ["作業少", "輕鬆"]);
  const groupWork = given.group_work || inferGroup(text);
  const evidence = hasEvidence(course);
  const unknowns = [examLoad, homeworkLoad, groupWork].filter((value) => value === "未註記").length;

  return {
    examLoad,
    homeworkLoad,
    groupWork,
    confidence: evidence && unknowns <= 1 ? "中" : "低",
    note: evidence ? "若心得與課綱衝突，正式版會以最新課綱和多篇心得加權。" : "目前缺少公開心得或課綱，先用課名與課程類型推估。"
  };
}

function inferLoad(text, heavyWords, lightWords) {
  if (lightWords.some((word) => text.includes(word.toLowerCase()))) return heavyWords.includes("考試") ? "考試少" : "作業少";
  const hits = heavyWords.filter((word) => text.includes(word.toLowerCase())).length;
  if (hits >= 2) return heavyWords.includes("考試") ? "考試多" : "作業多";
  if (hits === 1) return heavyWords.includes("考試") ? "有考試" : "有作業";
  return "未註記";
}

function inferGroup(text) {
  if (/(不需分組|不用分組|個人)/.test(text)) return "不需分組";
  if (/(分組|group|team)/.test(text)) return "需要分組";
  return "未註記";
}

function meter(value) {
  return `<div class="meter">${[1, 2, 3, 4, 5].map((i) => `<span class="${i <= value ? "on" : ""}"></span>`).join("")}</div>`;
}

function renderSchedule(selected) {
  const map = new Map();
  selected.forEach((course) => course.time.forEach((slot) => map.set(slot, course)));
  const headers = [`<div class="cell header"></div>`, ...days.map((day) => `<div class="cell header">${dayLabels[day]}</div>`)];
  const rows = [headers.join("")];
  [1, 2, 3, 4, 5, 6, 7, 8, 9].forEach((period) => {
    rows.push(`<div class="cell period">${period}</div>`);
    days.forEach((day) => {
      const course = map.get(`${day}-${period}`);
      rows.push(`<div class="cell ${course ? "course" : ""}">${course ? course.name : ""}</div>`);
    });
  });
  document.querySelector("#scheduleGrid").innerHTML = rows.join("");
}


function renderReviewPolicy() {
  const policies = requirements.review_policy || [];
  document.querySelector("#reviewPolicy").innerHTML = policies.map((item) => `
    <div class="policy-item">
      <strong>${item.title}</strong>
      <span>${item.description}</span>
    </div>
  `).join("");
}


function formatTime(slot) {
  const [day, period] = slot.split("-");
  return `${dayLabels[day]} ${period}`;
}

function preferenceLabel(value) {
  return { balanced: "平衡", sweet: "甜", cool: "涼", hard: "硬" }[value];
}

boot().catch((error) => {
  document.body.innerHTML = `<pre>載入資料失敗：${error.message}</pre>`;
});

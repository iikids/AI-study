"""Offline UI regression test for student sharing and delayed coach responses.

Requires the existing apps/web dependencies and Python Playwright. No running
application, network access, real students, or real report links are used.
"""

from pathlib import Path
from subprocess import run

from playwright.sync_api import Error, sync_playwright

WEB = Path(__file__).resolve().parents[1] / "apps/web"

# Load the two production components, replacing network calls and unrelated
# widgets with isolated in-memory fixtures. Delayed requests finish on demand.
BUILD = r"""
const build = require("esbuild").build;
const mocks = `
export const useWorkspaceStore = fn => fn({ tracks: [], tracksLoaded: true, competition: "oi" });
export const useAuthStore = fn => fn({ user: { role: "student" } });
export const useAiTutorStore = fn => fn({
  pendingPrompt: window.quote,
  clearPendingPrompt: () => { window.quote = null; }
});
export const api = window.fixture;
export class ApiError extends Error {}
export const PageLoader = () => "Loading";
export const ClassAttention = () => null;
export const StudentPoolPickerModal = () => null;
export const VerdictBadge = () => null;
export const ExamReadinessCard = () => null;
export default () => null;
`;
const source = `
import { createRoot } from 'react-dom/client';
import { TeacherClassesPage } from './src/pages/teacher/TeacherClassesPage';
import { AiTutorDrawer } from './src/components/AiTutorDrawer';
const root = createRoot(document.querySelector('main'));
window.teacher = () => root.render(<TeacherClassesPage/>);
window.tutor = (open = true) => root.render(
  <AiTutorDrawer open={open} onClose={() => {}} lessonId="a"
    code={'int x = 1; // private comment\\ncout << x;'} />
);
`;
build({
  stdin: { contents: source, resolveDir: process.cwd(), loader: 'tsx' },
  plugins: [{ name: 'fixtures', setup(b) {
    b.onResolve({filter: /^@\/|^\.\/(?:StudentPoolPickerModal|MarkdownRenderer)$/},
      args => ({path: args.path, namespace: 'fixture'}));
    b.onLoad({filter: /.*/, namespace: 'fixture'}, () => ({contents: mocks}));
  }}],
  bundle: true, write: false, jsx: 'automatic',
}).then(result => process.stdout.write(result.outputFiles[0].contents));
"""

FIXTURE = r"""
window.waiting = {};
window.sent = [];
const wait = key => new Promise(resolve => { waiting[key] = resolve; });
const room = id => ({ id, name: id, student_count: 2, track_code: 'oi_csp_j' });
const link = id => ({ id, student_id: id, share_path: '/report-' + id, expires_at: '2030-01-01' });
window.roster = (id, names) => ({
  class_info: room(id), track_code: 'oi_csp_j', nodes: [],
  students: names.map(user_id => ({ user_id, display_name: user_id, scores: {}, avg_mastery: 0 }))
});
window.detail = id => ({
  student: { id, username: id, display_name: 'detail-' + id },
  mastery: [], recent_submissions: [], exam_attempts: []
});
window.fixture = {
  getCoachClasses: async () => ['room1', 'room2'].map(room),
  getClassHeatmap: id => wait(id),
  getCoachStudent: id => wait(id),
  getParentReportLinks: async id => [link(id), link('foreign')],
  createParentReportLink: () => wait('create'),
  getTeacherStudentExamReadiness: async () => null,
  getAiQuota: async () => ({ locked_by_exam: false }),
  getAiSessions: async () => ({ sessions: [] }),
  askTutor: async data => { sent.push(data); return { session_id: 'local', reply: 'ok' }; }
};
"""


def teacher_check(page):
    page.evaluate("teacher()")
    page.wait_for_function("!!waiting.room1")
    page.get_by_label("选择班级").select_option("room2")
    page.wait_for_function("!!waiting.room2")
    page.evaluate("waiting.room2(roster('room2', ['Amy', 'Ben']))")
    page.get_by_text("Amy", exact=True).wait_for()
    page.evaluate("waiting.room1(roster('room1', ['Other']))")
    page.get_by_text("Amy", exact=True).click()
    page.get_by_label("关闭抽屉").click()
    page.get_by_text("Ben", exact=True).click()
    page.evaluate("waiting.Ben(detail('Ben'))")
    page.get_by_text("detail-Ben", exact=True).wait_for()
    page.evaluate("waiting.Amy(detail('Amy'))")
    page.get_by_text("生成家长学情链接", exact=True).click()
    text = page.locator("main").inner_text()
    assert "detail-Ben" in text and "/report-Ben" in text
    assert all(label not in text for label in ("Other", "detail-Amy", "/report-Amy", "/report-foreign"))
    page.get_by_label("关闭抽屉").click()
    page.get_by_text("Amy", exact=True).click()
    page.evaluate("waiting.Amy(detail('Amy'))")
    page.get_by_text("detail-Amy", exact=True).wait_for()
    page.evaluate("waiting.create({...link('Ben'), share_path:'/report-late'})")
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert "/report-late" not in page.locator("main").inner_text()


def student_check(page):
    page.evaluate("window.quote = { id: 1, message: '解释一下', selectedText: 'original', actionHint: 'explain' }")
    page.evaluate("tutor()")
    selection = page.get_by_label("准备发送的选段")
    selection.wait_for()
    assert not page.evaluate("sent.length")
    selection.fill("edited quote")
    page.get_by_role("checkbox").check()
    snippet = page.get_by_label("准备发送的代码")
    assert "private comment" not in snippet.input_value()
    snippet.fill("cout << x;")
    page.get_by_label("发送", exact=True).click()
    page.wait_for_function("sent.length === 1")
    data = page.evaluate("sent[0]")
    assert data["code"] == "cout << x;" and data["selected_text"] == "edited quote"
    assert not page.get_by_role("checkbox").is_checked()
    page.get_by_placeholder("写下你没想明白的地方").fill("再问一句")
    page.get_by_label("发送", exact=True).click()
    page.wait_for_function("sent.length === 2")
    assert page.evaluate("sent[1].code === null && sent[1].selected_text === null")


if __name__ == "__main__":
    bundle = run(["node", "-e", BUILD], cwd=WEB, capture_output=True, check=True).stdout.decode("utf-8")
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True)
        except Error:
            browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        page.route("**/*", lambda route: route.abort())
        page.set_default_timeout(4000)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.set_content("<main></main>")
        page.add_script_tag(content=FIXTURE)
        page.add_script_tag(content=bundle)
        teacher_check(page)
        student_check(page)
        assert not errors, errors
        browser.close()
    print("Class and student switching, late links, and single-message previews passed.")

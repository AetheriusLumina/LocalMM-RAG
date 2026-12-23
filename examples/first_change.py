"""Try the real teaching selector with only Python. No credentials, service or file writes."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from localmm_rag.study_task import plan_turn, teaching_prompt


def preview(question, documents=False):
    plan = plan_turn(question, None, documents=documents)
    print("\n提问　" + question)
    if not plan["active"]:
        print("这一层未识别出专项教学任务。实际网页还会继续检索和判断。")
        return
    record = {}
    instructions = teaching_prompt(record, plan["kind"])
    print("选中　" + record["study_guide"]["section"])
    print(instructions.split(plan["kind"] + "\n", 1)[1].strip())


if __name__ == "__main__":
    if len(sys.argv) > 1:
        preview(" ".join(sys.argv[1:]))
    else:
        preview("我只要一个提示，先别说答案。")
        preview("刚才的条件变了，哪一步要重算？")
        preview("帮我找上次的笔记。")
        preview("这份文件里哪一栏需要核对？", documents=True)

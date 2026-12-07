"""降级规则引擎：无 API key 时保证系统完整可演示。

设计意图
--------
评委复现作品时几乎不会持有参赛者的 API key。若缺少 key 就白屏，
"系统稳定可复现"这一评分项会直接失分。

因此所有核心算法（先修校验、学分计算、冲突检测、排课）都是纯 Python
实现，与 LLM 无关。LLM 只负责两件事：生成自然语言解释、回答开放性问题。
本类用意图匹配 + 模板填充替代后者，保证离线环境下交互链路依然完整。
"""
from __future__ import annotations

import re
from typing import Any, Optional


class RuleEngineClient:
    """无网络依赖的规则引擎，接口与 MaaSClient 一致。"""

    # 意图关键词 -> 处理函数名
    # 说明：关键词匹配只是第一层兜底。更健壮的做法是「实体优先」
    # （先识别课程名/状态/目标这类封闭集实体，再决定回答）+
    # 小样本最近邻。当前版本用关键词 + 低置信度澄清兜底，
    # 避免"悄悄掉进通用回答"这种最伤体验的失败方式。
    _INTENTS: list[tuple[tuple[str, ...], str]] = [
        (("总结", "这份计划", "规划方案"), "_summarize_plan"),
        (("为什么", "怎么排", "依据", "理由"), "_explain_plan"),
        (("挂科", "挂了", "挂的", "不及格", "重修", "补考", "没过", "fail"), "_advise_retake"),
        (("考研", "研究生", "读研", "保研"), "_advise_postgrad"),
        (("出国", "留学", "申请"), "_advise_abroad"),
        (("提前毕业", "延毕", "延期"), "_advise_graduation"),
        (("先修", "前置", "依赖"), "_explain_prereq"),
        (("学分", "差多少", "缺口", "达成"), "_explain_credits"),
        (("选课", "怎么选", "建议选", "开课"), "_advise_course_selection"),
    ]

    def chat(
        self,
        messages: list[dict[str, str]],
        tools: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        user_text = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                user_text = msg.get("content", "")
                break

        context = self._extract_context(messages)
        handler = self._match_intent(user_text)
        content = getattr(self, handler)(user_text, context)

        return {"content": content, "tool_calls": None}

    def embed(self, text: str) -> list[float]:
        raise NotImplementedError("规则引擎不支持向量化，检索将使用关键词兜底")

    # ------------------------------------------------------------------
    # 意图匹配
    # ------------------------------------------------------------------
    def _match_intent(self, text: str) -> str:
        for keywords, handler in self._INTENTS:
            if any(k in text for k in keywords):
                return handler
        return "_general_answer"

    @staticmethod
    def _extract_context(messages: list[dict[str, str]]) -> dict[str, Any]:
        """从消息里提取结构化上下文（由 Agent 以 JSON 形式注入）。

        优先看 system 消息，其次看 user 消息——规划说明的场景下
        数据是拼在 user prompt 里的。
        """
        import json

        candidates: list[str] = []
        for msg in messages:
            if msg.get("role") == "system":
                candidates.append(msg.get("content", ""))
        for msg in messages:
            if msg.get("role") == "user":
                candidates.append(msg.get("content", ""))

        for content in candidates:
            match = re.search(r"\{.*\}", content, re.S)
            if not match:
                continue
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                continue
        return {}

    # ------------------------------------------------------------------
    # 各意图的回答模板
    # ------------------------------------------------------------------
    def _summarize_plan(self, question: str, ctx: dict[str, Any]) -> str:
        """总结规划方案本身（区别于回答具体问题）。"""
        name = ctx.get("name") or "同学"
        gap = ctx.get("overall_gap")
        modules = ctx.get("modules") or []
        semesters = ctx.get("semesters") or []

        gaps = [m for m in modules if (m.get("gap") or 0) > 0]
        gap_desc = (
            "、".join(f"{m['module']}（差 {m['gap']}）" for m in gaps[:3])
            if gaps else "各模块均已达标"
        )

        parts = [f"{name}，你的整体学分缺口是 {gap} 学分，主要集中在{gap_desc}。"]
        if semesters:
            parts.append(f"系统已为你安排 {len(semesters)} 个学期的修读计划，")
            loads = "、".join(str(s.get("total_credits")) for s in semesters)
            parts.append(f"各学期学分分布为 {loads} 学分，")
            parts.append("已按先修关系排序并控制难度均衡。")
        else:
            parts.append("请先在首页生成规划。")

        failed = ctx.get("failed_courses") or []
        if failed:
            names = "、".join(
                f.get("name", "") if isinstance(f, dict) else str(f) for f in failed
            )
            parts.append(f"注意 {names} 需要重修，已优先排入计划最前学期。")

        return "".join(parts)

    def _explain_plan(self, question: str, ctx: dict[str, Any]) -> str:
        semesters = ctx.get("semesters") or []
        if not semesters:
            return "当前还没有生成修读计划，请先在工作台点击「重新规划」。"

        lines = ["这份计划是按以下三条规则排出来的：\n"]
        lines.append(
            "**第一，先修关系优先。** 每门课只有在它的全部先修课都排在更早学期时，"
            "才会被安排。系统用拓扑排序处理这个约束，保证不会出现「先修没修就修后续」的情况。"
        )
        lines.append(
            "\n**第二，缺口大的模块优先。** 系统先算你各模块的学分缺口，缺口大的模块对应的课程优先排入。"
        )
        lines.append(
            "\n**第三，难度分散。** 每学期高难度课程（难度 4-5）控制在 2 门以内，避免某一学期压力过大。\n"
        )

        detail = []
        for sem in semesters[:4]:
            names = "、".join(c.get("name", "") for c in sem.get("courses", [])[:5])
            detail.append(
                f"- **{sem.get('semester')}**：{sem.get('total_credits')} 学分，"
                f"包括{names}等"
            )
        if detail:
            lines.append("\n具体安排：")
            lines.extend(detail)
        return "\n".join(lines)

    def _advise_retake(self, question: str, ctx: dict[str, Any]) -> str:
        failed = ctx.get("failed_courses") or []
        if not failed:
            return (
                "从你的成绩单看，目前没有不及格记录，这一点很好。\n\n"
                "需要提醒的是，如果后续出现挂科，处理原则是：\n"
                "1. 先判断这门课是不是后续课程的先修。如果是（比如数据结构、高等数学），"
                "必须尽快重修，否则会连锁阻断后续课程\n"
                "2. 重修建议安排在下一学期，不要拖到大四清考\n"
                "3. 成绩单会保留不及格记录，但绩点按最高成绩计算"
            )

        names = "、".join(
            f"{c.get('name')}（{c.get('score')} 分）" if isinstance(c, dict) else str(c)
            for c in failed
        )
        lines = [f"你目前有 {len(failed)} 门课程未通过：{names}。\n"]
        lines.append("**处理建议：**\n")
        lines.append(
            "1. **优先确认是否为先修课。** 如果挂的是数据结构、高等数学这类枢纽课程，"
            "它会阻断后面一大片课程，必须最优先重修"
        )
        lines.append(
            "2. **下一学期立即重修。** 跟班重修是最稳的方式，暑期单开班可以作为备选"
        )
        lines.append(
            "3. **调整后续计划。** 重修会占用学分额度，需要把原计划中部分课程往后推，"
            "系统已经在校验报告里标出了受影响的下游课程"
        )
        lines.append(
            "\n如果这门课挂的是专业核心课，建议在重修的同时对照培养方案确认："
            "它的下游课程还有几门、剩余学期是否够排。系统会给出可行性判断。"
        )
        return "\n".join(lines)

    def _advise_postgrad(self, question: str, ctx: dict[str, Any]) -> str:
        gpa = ctx.get("gpa")
        weak = ctx.get("weak_subjects") or []
        lines = ["考研准备可以从三个层面看：\n"]
        lines.append(
            "**课程层面。** 计算机专业考研专业课多数院校考 408，即数据结构、计算机组成原理、"
            "操作系统、计算机网络。这四门正是专业核心课，认真学好即可，不需要额外补课。"
        )
        lines.append(
            "\n**数学层面。** 高等数学、线性代数、概率论与数理统计是考研数学的基础。"
        )
        if weak:
            lines.append(
                f"从你的成绩单看，{('、'.join(weak))} 成绩偏低，建议大三时系统复习一遍，"
                "不要只靠考研冲刺。"
            )
        else:
            lines.append("你的数学类课程成绩都还不错，这是优势。")

        if isinstance(gpa, (int, float)):
            if gpa >= 3.5:
                lines.append(
                    f"\n**绩点层面。** 你当前 GPA {gpa:.2f}，在保研线上，可以同时准备保研和考研两条路。"
                )
            elif gpa >= 3.0:
                lines.append(
                    f"\n**绩点层面。** 你当前 GPA {gpa:.2f}，保研竞争力一般，建议以考研为主。"
                )
            else:
                lines.append(
                    f"\n**绩点层面。** 你当前 GPA {gpa:.2f}，偏低。如果有低分课程，"
                    "可以考虑重修提升（绩点按最高分计算）。"
                )

        lines.append(
            "\n**时间安排建议。** 大三上学期完成主要核心课，大三下学期只保留 1-2 门课程，"
            "把时间留给备考。如果报考人工智能方向，建议选修机器学习、深度学习，复试常问。"
        )
        return "\n".join(lines)

    def _advise_abroad(self, question: str, ctx: dict[str, Any]) -> str:
        gpa = ctx.get("gpa")
        lines = ["出国申请主要看三块：绩点、课程背景、项目经历。\n"]
        if isinstance(gpa, (int, float)):
            if gpa >= 3.5:
                lines.append(f"**绩点。** 你当前 GPA {gpa:.2f}，可以冲名校。")
            elif gpa >= 3.0:
                lines.append(
                    f"**绩点。** 你当前 GPA {gpa:.2f}，达到多数院校基本线，"
                    "但申名校偏弱，可以考虑重修低分课程提分。"
                )
            else:
                lines.append(
                    f"**绩点。** 你当前 GPA {gpa:.2f}，偏低。建议优先重修低分课程，"
                    "绩点按最高成绩计算，提升空间较大。"
                )
        lines.append(
            "\n**课程背景。** 除了核心课，建议选修与目标方向相关的课程。"
            "申人工智能方向的话，机器学习、深度学习、自然语言处理都是加分项。"
        )
        lines.append(
            "\n**项目经历。** 海外院校普遍看重科研和项目，建议参与教师科研项目或学科竞赛。"
            "这一点比多修几门课更重要。"
        )
        return "\n".join(lines)

    def _advise_graduation(self, question: str, ctx: dict[str, Any]) -> str:
        return (
            "**提前毕业**需同时满足三个条件：修满 160 学分、平均绩点 3.0 以上、完成毕业设计，"
            "且须在第五学期末提出申请。\n\n"
            "这意味着前五个学期要修满绝大部分学分，每学期接近学分上限且不能有挂科，难度较大。"
            "从你的情况看，建议先算清楚剩余学期能否排下所有必修课——系统生成的计划里，"
            "如果最后一个学期还有大量课程，说明提前毕业不可行。\n\n"
            "**延期毕业**最长两年。延期期间需按学期注册缴费。"
            "关键是要及早发现学分不足，建议每学期末自查一次各模块达成度。"
        )

    def _explain_prereq(self, question: str, ctx: dict[str, Any]) -> str:
        return (
            "先修关系是选课中最容易踩坑的地方。系统里有三条硬约束：\n\n"
            "**第一，先修课必须先通过。** 不是「修过」就行，必须及格。"
            "如果先修课正在修读但成绩未出，可以凭任课教师证明申请人工放行，"
            "但先修课最终不及格的话，后续课程成绩作废。\n\n"
            "**第二，先修关系会连锁传导。** 比如数据结构没修，"
            "操作系统、数据库、算法设计、编译原理全都修不了。"
            "这也是为什么系统把数据结构安排在计划的最前面。\n\n"
            "**第三，同课程不同层次不能互替。** 高等数学 B 不能替代高等数学 A 的先修要求。\n\n"
            "你可以打开「课程依赖图」直观看到这些关系：节点是课程，箭头是先后顺序。"
            "灰色是已修，蓝色是计划中，红色是需要重修的。"
        )

    def _explain_credits(self, question: str, ctx: dict[str, Any]) -> str:
        modules = ctx.get("modules") or []
        overall_gap = ctx.get("overall_gap")
        if not modules:
            return "请先在工作台生成一次规划，系统会算出各模块的学分达成度。"

        lines = ["各模块学分情况如下：\n"]
        for m in modules:
            status = "已达成" if m.get("gap", 1) <= 0 else f"还差 {m.get('gap')} 学分"
            lines.append(
                f"- **{m.get('module')}**：要求 {m.get('required')} 学分，"
                f"已修 {m.get('earned')} 学分，{status}"
            )
        if overall_gap is not None:
            lines.append(f"\n总计还差 **{overall_gap} 学分**。")
        lines.append(
            "\n按剩余学期平均分配的话，每学期大约需要修 18-20 学分。"
            "如果某个学期缺口特别大，说明需要调整排课节奏。"
        )
        return "\n".join(lines)

    def _advise_course_selection(self, question: str, ctx: dict[str, Any]) -> str:
        return (
            "选课的核心不是「选够学分」，而是「难度搭配合理」。三条建议：\n\n"
            "**第一，每学期高难度课不超过 2 门。** 难度 4-5 的课程（操作系统、编译原理、算法设计）"
            "同时修三门以上，很容易全线崩盘。\n\n"
            "**第二，先修课不要往后拖。** 数据结构、高等数学这类枢纽课程一旦延后，"
            "后面一大片课程都会连锁延误。\n\n"
            "**第三，注意开课学期。** 有些课只在秋季或只在春季开，错过要等一年。"
            "选课前核对开课学期，代码 1 是秋季，2 是春季，"
            "标注「1,2」表示两季都开。\n\n"
            "系统生成的计划已经考虑了这三条，你可以在甘特图上看到每学期的学分和难度分布。"
        )

    def _general_answer(self, question: str, ctx: dict[str, Any]) -> str:
        """低置信度兜底：展示能力清单，而不是硬编一段通用回答。

        设计理由：悄悄掉进"通用回答"是最伤体验的失败方式——
        用户会觉得系统在敷衍。把失败变成引导，既兜住漏匹配，
        又传达"系统清楚自己能干什么"。
        """
        name = ctx.get("name") or "同学"
        gpa = ctx.get("gpa")
        gap = ctx.get("overall_gap")

        head = f"{name}你好。"
        if isinstance(gpa, (int, float)):
            head += f"你当前 GPA {gpa:.2f}，"
        if gap is not None:
            head += f"距离毕业要求还差 {gap} 学分。"

        return (
            head
            + "\n\n我没能确定你的具体问题。我可以基于你的成绩单和培养方案诊断这些场景：\n\n"
            "① **挂科影响**：某门课挂了，会连带影响哪些后续课程\n"
            "② **学分缺口**：各模块还差多少，怎么补齐\n"
            "③ **排课可行性**：剩余学期能否排下全部必修课\n"
            "④ **先修与开课季节**：为什么某门课必须排在特定学期\n"
            "⑤ **考研/出国准备**：需要强化哪些课程\n\n"
            "你可以点左侧快捷问题，或用「课程名 + 你的问题」再问一次，"
            "例如「数据结构挂了怎么办」。"
        )

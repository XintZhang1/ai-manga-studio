"""Find deterministic conflicts in the performed text. Unresolved people and imagery stay unscored."""

import re


class ActingLogicError(ValueError):
    rule = "PROMPT.ACTING_LOGIC"

    def __init__(self, issues):
        self.issues = issues
        super().__init__("；".join(issues))


FRAME = re.compile(r"^\[?F(\d+)\s*[-–—至]\s*F?(\d+)\]?\s*(.*)$")
SECONDS = re.compile(r"^(\d+(?:\.\d+)?)[–—-](\d+(?:\.\d+)?)s$")
HEADINGS = {"【分时表演】", "镜头内分时表演", "【镜头内分时表演】", "【分时镜头与表演卡】", "【镜内调度】"}
LABEL = re.compile(r"(?<![A-Za-z0-9_])([AC]\d{2,3})(?![A-Za-z0-9_])")
QUOTED = re.compile(r"“[^”]*”|「[^」]*」|‘[^’]*’|\"[^\"\n]*\"")
TOKEN = re.compile(r"F(\d+)(?:\s*[-–—至]\s*F?(\d+))?")
SEQUENCE = re.compile(
    r"随后|接着|然后|下一刻|过了.{0,3}(?:秒|拍)|才(?:开始|重新)?|转而|再(?=次|把|睁|闭|站|坐|拿|抬|用|望)"
)
IGNORE = re.compile(
    r"不能|不得|禁止|不要|尚未|还没|没有|并未|并非|不是|不会|不用|不必|未曾|如果|仿佛|像是|准备|打算|想要|差点|以为|本来想|避免|等到|想起|看见|发现|先前|方才|刚才|竟肯|宁肯|愿意|不肯"
)
HELD = re.compile(r"全程|一直|始终|整拍|整段|全镜|从头到尾")
TOGETHER = re.compile(r"同时|却仍|却又|与此同时|同一瞬")
PARALLEL_CLAUSE = re.compile(r"(?=与此同时|(?<!与此)同时|同一瞬间|一边(?=(?:用)?[左右双两]手))")
GRIP = re.compile(
    r"(?:双手|两只手|两手)(?:(?:始终|一直|同时|依然|仍然|继续|牢牢|共同|稳稳|紧紧|一齐|还|都|仍|用力|地)\s*)*"
    r"(?:托着|托住|捧着|捧住|端着|端住|抱着|抱住|提着|拎着|握持|举着|拿着|拿稳|握着|扶着)\s*"
    r"(?:唯一的|唯一|同一(?:只|把|个|件)?|面前的|眼前的|这只|那只|那个|这个|一个|一只|一件|一把|一方)?"
    r"(?P<object>P\d{2,3}|[\u4e00-\u9fff]{1,16})"
)
MANUAL_TASK = re.compile(
    r"(?P<hand>[左右](?:手|掌))(?:的)?(?:指尖|拇指|指腹)?"
    r"(?:(?:还|又|同时|仍|也|轻轻|继续|顺势|微微|正|在|去|用力|慢慢|缓缓|随即|地)\s*)*"
    r"(?P<verb>推开|推动|推|拉开|打开|关上|敲响|敲|掀开|扣紧|整理|抚平|抻平|拢好|拢住|系上|拾起|捡起|接过|拿起|捧起|提起|牵住|握住|拿着)\s*"
    r"(?:(?:面前|身前|身旁|手边|自己|她|他)的?|这只|那只|这扇|那扇|这件|那件|另一只|另一件|另一把)?"
    r"(?P<object>P\d{2,3}|[\u4e00-\u9fff]{1,14})"
)
SHIFT_HANDS = re.compile(r"腾出(?:一只|[左右])手|(?:转托|改托|换到|移到|转交|改由|改用|改成|转到).{0,8}[左右](?:前臂|臂|手|掌)")
INSTRUCTIONAL = re.compile(r"反例|错误示范|错误演法|假设|不应|别演成|别把|切忌|若|假如|看着|看对方")
NEGATIVE_EXAMPLE = re.compile(r"(?:反例|错误示范|错误演法|错误示例)[：:]?[^。！？\n]*")
# Only concrete state descriptions. A blink or closing motion alone does not declare an interval.
STATES = {
    "双眼": {
        "合": r"双眼(?:一直|始终|仍然|仍)?(?:紧闭|闭合|合着)|(?:闭着|紧闭|合上|闭上)(?:双眼|眼睛)|闭着眼(?:睛)?",
        "开": r"双眼(?:一直|始终|仍然|仍)?(?:睁着|睁开)|(?:睁着|睁开)(?:两眼|双眼|眼睛)|睁着眼",
    },
    "支撑": {
        "坐": r"坐着|坐在(?:椅|凳|床|石沿|地上)|坐稳在",
        "站": r"站在(?:原地|床边|门口|灶边|地上|身边|街边)|站着不动",
    },
    "视线": {
        "左": r"(?:视线|目光)(?:始终|仍|一直)?(?:望向|看向|朝向|锁在|停在)(?:画面|银幕)左",
        "右": r"(?:视线|目光)(?:始终|仍|一直)?(?:望向|看向|朝向|锁在|停在)(?:画面|银幕)右",
    },
    "可见": {
        "画外": r"(?:全程|仍在|留在|始终在|处于|只在|在)画外|完全出画",
        "入画": r"出现在画面(?:中|里)|(?:面部|脸部|双手|全身|身形)(?:在画面中)?清晰可见|镜头拍到(?:其|他的|她的)?(?:脸|双手|全身)",
    },
}
for side in ("左", "右"):
    STATES[side + "手位置"] = {
        "背后": rf"(?:双手|两手|{side}手)(?:一直|都|仍|始终)?(?:背在|放在|藏在)身后",
        "前方": rf"{side}手(?:正|还|仍)?(?:推开门|推门|向前伸|伸到身前|扶住面前)",
    }
PROP_NOUN = (
    r"木制锅铲|木锅铲|锅铲|木铲|毛巾|手帕|纸袋|布包|水壶|木杯|陶杯|杯子|药箱|差事牌|腰牌|钥匙|面包|盘子|信封"
)
NOUN = re.compile(r"(?P<name>" + PROP_NOUN + r"|P\d{2,3})(?![A-Za-z0-9_])")
HOLD = re.compile(
    r"(?P<persist>仍然|仍旧|仍|还|继续|始终|一直)?(?:用(?:自己的)?[左右]手)?(?:在)?(?:手里|手中)?(?:紧)?(?:握着|拿着|攥着|握住不放|托着)"
)
PICK = re.compile(r"捡起|拾起|拾回|捡回|接过|接稳|接住|拿起|取回|取过|抄起|重新握住|换到|转到|换手|交回")
DROP = re.compile(r"放下|放到|松开|放开|丢下|搁下|搁在|放回|放在|丢在|挂回")
HAND = re.compile(r"(左手|右手|双手)")
COMMON = {"木制锅铲": "锅铲", "木锅铲": "锅铲", "木铲": "锅铲", "陶杯": "杯子", "木杯": "杯子"}
GIVEN = re.compile(r"(?:递给|交给|还给|塞给)([AC]\d{2,3}|[\u4e00-\u9fff]{2,9})")


def sections(prompt):
    lines = [s.strip() for s in prompt.splitlines() if s.strip()]
    start = next((i + 1 for i, s in enumerate(lines) if s in HEADINGS), None)
    if start is None:
        start = next((i for i, s in enumerate(lines) if FRAME.match(s)), 0)
    return lines[:start], lines[start:]


def names_in(plan, prompt):
    names = {k: k for k in LABEL.findall(prompt)}
    white = plan.get("director_contract", {}).get("white_model", {})
    for row in white.get("entries", []):
        if LABEL.fullmatch(row["id"]):
            names[row["id"]] = row["id"]
            name = re.split(r"[（(，、]", row.get("represents", ""))[0]
            if name:
                names[name] = row["id"]
    for code, name in re.findall(r"([AC]\d{2,3})\s*对应\s*([\u4e00-\u9fff]{2,10})(?=[，。、；\s])", prompt):
        names[name] = code
    for code, name in (plan.get("cast") or {}).items() if isinstance(plan.get("cast"), dict) else ():
        if isinstance(name, str):
            names[name] = code
    short = {}
    for name, code in names.items():
        stripped = re.sub(r"^(?:成年|少年|童年)", "", name)
        if name != stripped:
            short.setdefault(stripped, set()).add(code)
    names.update(
        {name: next(iter(codes)) for name, codes in short.items() if len(codes) == 1 and name not in names}
    )
    return names


def beats(lines, fps):
    """Yield source lines with inclusive times. Do not turn summary/end-state cards into a second performance."""
    has_timing = any(FRAME.match(s) or SECONDS.match(s) for s in lines)
    t = (0, 0)
    for s in lines:
        if s.startswith("【") and s.endswith("】"):
            break
        if match := FRAME.match(s):
            yield int(match[1]), int(match[2]), match[3]
        elif match := SECONDS.match(s):
            t = round(float(match[1]) * fps), round(float(match[2]) * fps) - 1
        elif s.startswith("可见表演："):
            yield *t, s.partition("：")[2]
        elif not has_timing:
            yield 0, 0, s


def first_appearances(plan, preamble):
    white = plan.get("director_contract", {}).get("white_model", {})
    first = {}
    for line in preamble:
        m = re.match(r"([AC]\d+)\s+[^。]*。首见F(\d+)", line)
        if m:
            first[m[1]] = int(m[2])
    for w in white.get("performance_windows", []):
        for actor, info in w.get("arrivals", {}).items():
            first[actor] = min(first.get(actor, info["frame"]), info["frame"])
    return first


def verify_order(lines, preamble, contract, issues):
    """Only compare literal cues in performed lines. Quoted dialogue is compared as a whole."""
    text = "\n".join(line for _, _, line in lines)
    reserved = list(contract.get("next_shot_lines", []))
    for h in preamble:
        reserved += re.findall(
            r"“([^”]+)”(?:这句台词|这句|一句)?(?:全部|完整)?(?:留到|留给|只在)下(?:一|个)?镜", h
        )
        reserved += re.findall(r"下(?:一|个)?镜(?:才|再)(?:说|讲|开口说)[：:\s]*“([^”]+)”", h)
    for phrase in reserved:
        if any(
            phrase.strip("。！？!?") == m.group()[1:-1].strip("。！？!?")
            and not re.search(
                r"(?:不说|别说|不应说|没有说|不让.{0,6}说|台词留到下一镜)[：:\s]*$",
                text[max(0, m.start() - 18) : m.start()],
            )
            for m in QUOTED.finditer(text)
        ):
            issues.append("对白“" + phrase + "”留给下一镜，本镜表演中已出现")
    for row in contract.get("before", []):
        a, b = row["first"], row["then"]
        if b in text and (a not in text or text.index(b) < text.index(a)):
            start = next(s for s, _, line in lines if b in line)
            reason = "缺少指定的前提" if a not in text else "先于指定的前提"
            issues.append(f"F{start} 的动作“{b}”{reason}“{a}”")


def verify_scheduled_actions(lines, contract, issues):
    """Compare affirmative, performed action cues with their permitted white-model windows."""
    checks = 0
    for rule in contract.get("scheduled_actions", []):
        allowed = rule["windows"]
        if not allowed or any(len(window) != 2 or not 0 <= window[0] <= window[1] for window in allowed):
            raise ValueError("已编排动作须指定一个或多个有效白模帧段。")
        cue = re.compile(rule["pattern"])
        for start, end, line in lines:
            if any(lo <= start and end <= hi for lo, hi in allowed):
                continue
            for clause in re.split(r"[，,。！？；;：:\n]", QUOTED.sub("对白", line)):
                for match in cue.finditer(clause):
                    lead = clause[:match.start()]
                    if IGNORE.search(lead) or re.search(r"别|不拍|不写|不让|不应|不宜|未到|等到|留待|留给|上一拍|下一拍|本来|不必", lead):
                        continue
                    if re.search(r"之前|以前|以后才|还要等|要等到|留在下|留给下", clause[match.end():]):
                        continue
                    issues.append(f"F{start}–{end} 的“{clause.strip()}”超出白模安排。{rule['meaning']}")
            checks += 1
    return checks


def verify_doors(lines, preamble, issues):
    # “首帧两扇门关闭” is an initial condition. Only an explicitly permanent latch
    # contradicts an opening later. Keep the two leaves separate in screen space.
    checks = 0
    setup = "\n".join(preamble)
    for side in ("左", "右"):
        leaf = side + r"(?:侧)?(?:门扇|扇门|扇)"
        fixed = leaf + r"(?:木门|门板)?(?:闩住[，,]\s*)?(?:始终|一直|全程)(?:保持)?(?:闩住|关闭|闭合)"
        shot_lock = re.search(fixed, setup)
        opening = (
            r"(?:推开|打开)(?:了|这|那|从屋外看(?:的)?)?"
            + leaf
            + r"|"
            + leaf
            + r"(?:木门|门板)?(?:也|正在|向内|向里|自动|随之|自己|慢慢|逐渐|缓缓)*(?:打开|开启|被推开)"
        )
        for start, end, line in lines:
            evidence = shot_lock or re.search(fixed, line)
            if not evidence:
                continue
            checks += 1
            for clause in re.split(r"[，。！？；\n]", QUOTED.sub("", line)):
                match = re.search(opening, clause)
                if (
                    match
                    and not IGNORE.search(clause[: match.start()])
                    and not re.search(r"之前|以前|前一刻", clause[match.end() : match.end() + 4])
                ):
                    issues.append(f"F{start}–{end}“{clause.strip()}”与门扇固定状态“{evidence[0]}”冲突")
    return checks


def prop_events(clause, actor, names, unique, state, frame, issues, exact):
    nouns = list(NOUN.finditer(clause))
    if len(nouns) != 1 or not actor:
        return 0
    noun = nouns[0]
    prop = COMMON.get(noun[0], noun[0])
    if prop not in unique:
        return 0
    # The subject of a transfer remains the giver; its counterpart is read only after the verb.
    give = GIVEN.search(clause)
    dest = next(
        (v for n, v in sorted(names.items(), key=lambda p: -len(p[0])) if give and give[1].startswith(n)),
        None,
    )
    hold = HOLD.search(clause)
    pick = PICK.search(clause)
    drop = DROP.search(clause)
    event = give or pick or drop or hold
    if not event or (give and (not dest or dest == actor)):
        return 0
    if IGNORE.search(clause[: max(noun.end(), event.end())]):
        return 0
    # Restrict the untagged language to a direct object, including 把 X 放下.
    gap = clause[min(event.end(), noun.end()) : max(event.start(), noun.start())]
    if len(gap) > 12 or re.search(r"的(?:手|身影)|声|旁边|以(?:前|后)", gap):
        return 0
    if drop and drop.end() <= noun.start() and re.search(r"^(?:的|了的)$|(?:[上下中内里边处旁]面?|之中)的$", gap):
        # “那只放在石沿上的陶杯” describes the object already there.
        return 0
    if (drop and drop[0] in ("放在", "搁在") and noun.end() <= drop.start()
            and not re.search(r"(?:把|将)(?:那只|这只)?$", clause[:noun.start()])
            and re.match(r"(?:还|仍|依然|依旧|一直|始终|早已|已经|本来)", gap)):
        # “陶杯还稳稳地放在石沿上” reports the existing state, not a second release.
        return 0
    hand = HAND.search(clause[: noun.end()])
    hand = hand[1] if hand else None
    last = state.get(prop)
    if last and not pick:
        # A frame-local pronoun is not a different person merely because its key
        # differs from a named actor or a pronoun in another beat. A released prop
        # is ownerless regardless of who the next pronoun eventually identifies.
        certain_actors = "@" not in actor and "@" not in last["owner"]
        invalid = last["owner"] == "released" or (
            certain_actors and last["owner"] not in (actor, "unknown")
        )
        # Two people can guide one object during a transfer. An explicit grip after
        # a release, or an exclusive claim by another person, is independently testable.
        if invalid and (
            give
            or drop
            or (
                hold
                and (
                    hold["persist"]
                    or last["owner"] == "released"
                    or last.get("transferred")
                    or "独自" in clause
                )
            )
        ):
            issues.append(
                f"F{frame} {actor}“{clause}”：{prop}上次由{last['actor']}于F{last['frame']}“{last['words']}”，缺少接取动作"
            )
        if (
            hold
            and hand in ("左手", "右手")
            and last.get("hand") in ("左手", "右手")
            and hand != last["hand"]
            and last["owner"] == actor
            and (last.get("one_hand") or re.search(r"只用|单手", clause))
            and (
                hold["persist"]
                or "始终" in clause
                or (exact and last.get("exact") and last["frame"] == frame)
            )
        ):
            issues.append(
                f"F{frame} {actor}的{prop}从{last['hand']}变为{hand}，此前“{last['words']}”，此处“{clause}”"
            )
    if "@" in actor and not give and not pick and not drop and last:
        # No transfer occurred. A later, named claim must still be compared
        # against the established owner and hand, not an unresolved observer.
        return 1
    owner = dest if give else "released" if drop else "unknown" if "@" in actor else actor
    state[prop] = dict(
        owner=owner,
        hand=None if drop or give else hand,
        actor=actor,
        frame=frame,
        words=clause,
        exact=exact,
        transferred=bool(give),
        one_hand=bool(re.search(r"只用|单手", clause)),
    )
    return 1


def hand_capacity(clause, actor, frame, stop, exact, sequence, records, issues):
    """Compare a stated two-hand grip with an unrelated action at a provable overlap."""
    grip = GRIP.search(clause)
    action = MANUAL_TASK.search(clause)
    shift = SHIFT_HANDS.search(clause)
    release = re.search(r"放下|放回|搁下|松开|放开|递给|交给", clause)
    previous = records.setdefault(actor, {})
    if shift or release:
        change = shift or release
        before = clause[:change.start()]
        if not IGNORE.search(before) and not INSTRUCTIONAL.search(before):
            held = previous.get("grip")
            obj = re.search(r"(?:把|将)(?:这只|那只|这个|那个)?([^把将]{1,16})$", before)
            unrelated = (held and obj and obj[1] != "它" and obj[1] not in held[3]
                         and held[3] not in obj[1] and not (obj[1].endswith("子") and obj[1][:-1] in held[3]))
            if not unrelated and (shift or (held and (held[3] in clause or re.search(r"它|双手|两只手|两手|[左右]手|手指", clause)))):
                previous.clear()
    checks = 0
    for kind, match in (("grip", grip), ("task", action)):
        if not match:
            continue
        if IGNORE.search(clause[:match.start()]) or INSTRUCTIONAL.search(clause[:match.start()]):
            continue
        item = re.split(r"时|的同时|并且|并|但|却|直到|以后", match["object"])[0]
        if not item:
            continue
        other = previous.get("task" if kind == "grip" else "grip")
        explicit = bool(TOGETHER.search(clause) or "一边" in clause)
        locked = kind == "grip" and bool(HELD.search(clause))
        if other:
            lo, hi, other_exact, obj, was_locked, other_clause = other
            overlap = lo <= stop and hi >= frame
            same_time = explicit or (exact and other_exact) or (was_locked and not sequence)
            # A finger steadying the held object's own edge can belong to the original grip.
            if overlap and same_time:
                checks += 1
                if item not in obj and obj not in item:
                    issues.append(f"F{frame}–{stop} {actor}的双手占用冲突：“{other_clause}”与“{clause}”")
        previous[kind] = (frame, stop, exact, item, locked, clause)
    return checks


def check_acting_logic(plan, prompt, *, prior=None):
    """prior is the preceding *continuous* shot's returned report. Never pass it at a scene break."""
    options = plan.get("director_contract", {}).get("acting_logic") or plan.get("acting_logic", {})
    pre, raw = sections(prompt)
    lines = list(beats(raw, plan.get("fps", 24)))
    issues = []
    verify_order(lines, pre, options, issues)
    scheduled = verify_scheduled_actions(lines, options, issues)
    door_checks = verify_doors(lines, pre, issues)
    names = names_in(plan, prompt)
    pronouns = {}
    cast = plan.get("cast")
    actor_ids = set(cast) if isinstance(cast, dict) else set()
    declared = options.get("actor_pronouns", {})
    for code, who in declared.items():
        if who in ("她", "他") and (not actor_ids or code in actor_ids):
            pronouns.setdefault(who, set()).add(code)
    for code, who in re.findall(r"(?<![A-Za-z0-9_])([AC]\d{2,3})\s+(他|她)(?!们)", prompt):
        pronouns.setdefault(who, set()).add(code)
    known_codes = {code for codes in pronouns.values() for code in codes}
    for who in ("她", "他"):
        options_for_pronoun = pronouns.get(who, set())
        # Omitted cast members can share the same pronoun. Only a complete
        # roster (or the legacy explicitly tagged format) makes it unambiguous.
        if len(options_for_pronoun) == 1 and actor_ids <= known_codes:
            names[who] = next(iter(options_for_pronoun))
    scoped_pronouns = options.get("pronoun_windows", [])
    named = (
        re.compile("|".join(re.escape(x) for x in sorted(names, key=len, reverse=True))) if names else None
    )
    # A numeric prop ID, a singular declaration in the production notes, or an explicit
    # manifest entry distinguishes one object from multiple instances of the same kind.
    unique = set(options.get("unique_props", []))
    for m in re.finditer(r"(?:同一|唯一|仅有一)[把条只个件张根]?(?:的)?(" + PROP_NOUN + r")", prompt):
        unique.add(COMMON.get(m[1], m[1]))
    unique.update(re.findall(r"(?<![A-Za-z0-9_])P\d{2,3}(?![A-Za-z0-9_])", prompt))
    prop_ids = {}
    for line in pre:
        match = re.match(r"(P\d+)\s+[^＝=]+[＝=]([^，。\n]+)", line)
        if match:
            for obj in NOUN.finditer(match[2]):
                prop_ids.setdefault(COMMON.get(obj[0], obj[0]), set()).add(match[1])
    unique.update(p for p, ids in prop_ids.items() if len(ids) == 1)
    if prior is not None and plan.get("new_scene") is True:
        raise ValueError("换场首镜不能沿用上镜持物状态")
    props = {k: {**v, "exact": False} for k, v in (prior or {}).get("props", {}).items()}
    unique.update(props)
    arrivals = first_appearances(plan, pre)
    count = 0
    observed = 0
    states = {}
    hand_events = {}
    hand_checks = 0
    claims = 0
    earlier_start = -1
    for start, end, line in lines:
        if start > end:
            issues.append(f"表演窗F{start}–{end}的结束早于开始")
            continue
        if start < earlier_start:
            issues.append(f"表演窗F{start}–{end}排在F{earlier_start}开始的表演后")
        earlier_start = start
        actor = None
        exact = False
        frame = start
        stop = end
        prior_clause_actor = None
        unresolved_mentions = 0
        sentences = re.split(r"[。！？；;\n]", NEGATIVE_EXAMPLE.sub("", QUOTED.sub("对白", line)))
        phrases = ((i, p) for i, sentence in enumerate(sentences) for p in re.split(r"[，,：:]", sentence))
        for sentence_no, phrase in phrases:
            parts = ((bool(i) and j == 0, sub) for i, seq in enumerate(SEQUENCE.split(phrase))
                     for j, sub in enumerate(s for s in PARALLEL_CLAUSE.split(seq) if s))
            for is_sequence, part in parts:
                clause = part.strip()
                if not clause:
                    continue
                # A semantic switch from the narrator to another subject is scoped here.
                # Do not attach ambiguous third-person pronouns to an unlabelled previous beat.
                if is_sequence:
                    exact = False
                if tag := TOKEN.search(clause):
                    frame = int(tag[1])
                    stop = int(tag[2]) if tag[2] else frame
                    exact = True
                    if frame < start or stop > end or stop < frame:
                        # Directional prose may explicitly anticipate the next beat.
                        if not re.search(r"直到|下一拍|下一镜|要等|才会|将在", clause):
                            issues.append(f"表演窗F{start}–{end}含越界动作时间{tag[0]}")
                without = re.sub(
                    r"^(?:与此同时|同时|同一瞬间|一边|此时|而|但|却|接下来|这个时候|镜头中|画面内|画面中)\s*",
                    "",
                    TOKEN.sub("", clause).strip(),
                )
                head = named.match(without) if named else None
                if head and (head[0] not in ("他", "她") or not without.startswith(head[0] + "们")):
                    actor = names[head[0]]
                    if not tag and prior_clause_actor != actor:
                        frame = start
                        stop = end
                        exact = False
                elif re.match(r"^[他她](?!们)", without):
                    # In unlabelled prose, isolated pronouns have no persistent identity:
                    # they may refer to different people in the next beat or shot.
                    matches = {r["actor"] for r in scoped_pronouns
                               if r["pronoun"] == without[0] and r["start"] <= start
                               and r["end"] >= end and (not actor_ids or r["actor"] in actor_ids)}
                    if len(matches) == 1:
                        actor = next(iter(matches))
                    else:
                        unresolved_mentions += 1
                        actor = f"{without[0]}@{start}.{unresolved_mentions}"
                elif re.match(r"^(?:另一个人|另外一人|对方)", without):
                    actor = None
                if not actor:
                    # Imperatives such as “双手托着盒，同时用右手推门” have a shared
                    # implicit subject only within that sentence, unless the cast is singular.
                    if GRIP.match(without) or MANUAL_TASK.match(without.removeprefix("用")) or SHIFT_HANDS.search(without):
                        subject = next(iter(actor_ids)) if len(actor_ids) == 1 else f"同句主体@{start}.{sentence_no}"
                        hand_checks += hand_capacity(clause, subject, frame, stop, exact, is_sequence, hand_events, issues)
                    continue
                prior_clause_actor = actor
                hand_checks += hand_capacity(clause, actor, frame, stop, exact, is_sequence, hand_events, issues)
                propcount = prop_events(clause, actor, names, unique, props, frame, issues, exact)
                count += propcount
                for group, stateset in STATES.items():
                    for value, pattern in stateset.items():
                        for m in re.finditer(pattern, clause):
                            lead = clause[: m.start()]
                            if IGNORE.search(lead) or re.search(r"(?:的|着)(?:他|她)$", lead):
                                continue
                            observed += 1
                            explicit = exact or bool(HELD.search(clause)) or bool(TOGETHER.search(phrase))
                            key = (actor, group)
                            last = states.get(key)
                            if last:
                                previous, lo, hi, locked, word, old_exact = last
                                overlaps = lo <= stop and hi >= frame
                                if (
                                    previous != value
                                    and overlaps
                                    and not is_sequence
                                    and (locked or explicit and old_exact or TOGETHER.search(clause))
                                ):
                                    issues.append(
                                        f"F{frame}–{stop} {actor}的{group}冲突：“{word}”与“{clause}”"
                                    )
                            if group == "可见" and value == "入画" and stop < arrivals.get(actor, 0):
                                issues.append(f"F{frame} {actor}尚未入画，正文却要求“{clause}”")
                            states[key] = (
                                value,
                                frame,
                                stop,
                                bool(HELD.search(clause)) and not re.search(r"直到|直至", clause),
                                clause,
                                explicit,
                            )
                            claims += int(explicit)
    if issues:
        raise ActingLogicError(list(dict.fromkeys(issues)))
    return {
        "rule": "PROMPT.ACTING_LOGIC",
        "status": "checked",
        "timeline_rows": len(lines),
        "observed_states": observed,
        "time_scoped_states": claims,
        "prop_events": count,
        "hand_capacity_comparisons": hand_checks,
        "props": props,
        "ordered_pairs": len(options.get("before", [])),
        "scheduled_windows_checked": scheduled,
        "latched_door_windows_checked": door_checks,
        "scope": "明确主语、时间、道具和有字面依据的时序；其余演出或画面语义需逐拍复核。",
    }

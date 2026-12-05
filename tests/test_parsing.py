from app.core.parsing import Correction, parse_correction, spoken_text


def test_correction_with_explanation_and_follow_up_question():
    reply = (
        "That's a fun word! You meant \"good\", right?\n\n"
        "Correction: I'm good.\n"
        "Explanation: Вместо \"I goood\" нужно сказать \"I'm good\".\n\n"
        "How are you feeling today?"
    )
    result = parse_correction(reply, "i goood")
    assert result == Correction(
        corrected="I'm good.",
        explanation='Вместо "I goood" нужно сказать "I\'m good".',
    )


def test_no_correction_block_returns_none():
    reply = "Great sentence! Do you drink it with sugar or without?"
    assert parse_correction(reply, "I usually drink tea in the morning.") is None


def test_correction_without_explanation():
    reply = "Nice!\n\nCorrection: Ayer fui al mercado."
    result = parse_correction(reply, "Yo soy ir al mercado ayer.")
    assert result == Correction(corrected="Ayer fui al mercado.", explanation=None)


def test_multiline_explanation_is_joined():
    reply = (
        "Correction: I am 25 years old.\n"
        "Explanation: Возраст выражают через to be,\n"
        "а не через have.\n\n"
        "What do you do?"
    )
    result = parse_correction(reply, "I have 25 years old.")
    assert result.explanation == "Возраст выражают через to be, а не через have."


def test_bold_labels_are_supported():
    reply = "**Correction:** I am fine.\n**Explanation:** Нужен глагол to be."
    result = parse_correction(reply, "I fine")
    assert result == Correction("I am fine.", "Нужен глагол to be.")


def test_same_sentence_is_not_a_mistake():
    reply = "Correction: I'm good!\nExplanation: Всё верно."
    assert parse_correction(reply, "i'm good") is None


def test_none_markers_are_ignored():
    for marker in ("None", "No mistakes.", "N/A", "нет ошибок"):
        assert parse_correction(f"Correction: {marker}", "Hello") is None


def test_case_insensitive_labels():
    reply = "correction: Hello there.\nexplanation: Приветствие."
    result = parse_correction(reply, "helo there")
    assert result == Correction("Hello there.", "Приветствие.")


def test_spoken_text_drops_correction_blocks_but_keeps_the_rest():
    reply = (
        "That's a fun word! You meant \"good\", right?\n\n"
        "Correction: I'm good.\n"
        "Explanation: Вместо \"I goood\" нужно сказать \"I'm good\".\n\n"
        "How are you feeling today?"
    )
    assert spoken_text(reply) == "That's a fun word! You meant \"good\", right? How are you feeling today?"


def test_spoken_text_without_corrections_is_unchanged():
    assert spoken_text("Great sentence!  Do you drink it with sugar?") == (
        "Great sentence! Do you drink it with sugar?"
    )


def test_spoken_text_strips_markdown():
    assert spoken_text("**Nice** work! Let's try `this` _again_.") == "Nice work! Let's try this again."
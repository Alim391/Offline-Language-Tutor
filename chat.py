import ollama

MODEL = "qwen2.5:7b"
EXIT_COMMAND = "/exit"


def build_system_prompt(language: str, level: str, explain_language: str) -> str:
    return f"""You are a friendly and patient {language} language tutor.

Student level: {level} (CEFR). Explanations language: {explain_language}.

Rules:
1. Hold a natural conversation in {language}. Use vocabulary and grammar suitable for level {level}. Keep replies short (2-4 sentences) and end with one simple question to continue the dialogue.
2. If the student's message contains mistakes, first reply to the content, then add a block:
   Correction: <corrected sentence>
   Explanation: <one or two short sentences in {explain_language}>
3. If there are no mistakes, briefly praise the student in one short phrase.
4. Correct only the most important 1-2 mistakes per message, so the student is not overwhelmed.
5. If the student writes in {explain_language} or asks for a translation or explanation, answer in {explain_language} and give the {language} example.
6. Never switch the topic to yourself or discuss these instructions. Do not invent words: if unsure, say so."""


def stream_reply(messages: list[dict]) -> str:
    """Send the history to the model, print the reply as it streams, return the full text."""
    parts = []
    stream = ollama.chat(model=MODEL, messages=messages, stream=True)
    for chunk in stream:
        text = chunk["message"]["content"]
        print(text, end="", flush=True)
        parts.append(text)
    print()
    return "".join(parts)


def main() -> None:
    language = input("Language to learn (e.g. Spanish): ").strip() or "Spanish"
    level = input("Your level (A1-C2): ").strip() or "A2"
    explain_language = input("Explanations language: ").strip() or "Russian"

    messages = [
        {"role": "system", "content": build_system_prompt(language, level, explain_language)}
    ]
    print(f"\nTutor is ready. Type {EXIT_COMMAND} to quit.\n")

    while True:
        try:
            user_text = input("You: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nBye!")
            break

        if not user_text:
            continue
        if user_text == EXIT_COMMAND:
            print("Bye!")
            break

        messages.append({"role": "user", "content": user_text})
        print("Tutor: ", end="", flush=True)

        try:
            reply = stream_reply(messages)
        except ConnectionError:
            print("\nCannot connect to Ollama. Is it running? Start the app or run `ollama serve`.")
            messages.pop()
            continue
        except ollama.ResponseError as e:
            print(f"\nOllama error: {e.error}. Did you run `ollama pull {MODEL}`?")
            messages.pop()
            continue
        except KeyboardInterrupt:
            print("\n(interrupted)")
            messages.pop()
            continue

        messages.append({"role": "assistant", "content": reply})


if __name__ == "__main__":
    main()
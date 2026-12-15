"""Run a synthetic ticket in offline or live-model mode."""
import argparse
import os
import sys

from .triage import demo_triage, triage_with_model, validate_ticket


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ticket", help="Synthetic support-ticket text in quotes")
    parser.add_argument("--live", action="store_true",
                        help="Send ticket text to the configured model provider")
    args = parser.parse_args()
    try:
        ticket = validate_ticket(args.ticket)
        if args.live:
            from dotenv import load_dotenv
            from langchain.chat_models import init_chat_model

            load_dotenv()
            model_name = os.environ.get("LANGCHAIN_MODEL", "openai:gpt-6.2-sol")
            model = init_chat_model(model_name)
            result = triage_with_model(ticket, model)
            print(f"Mode: live model ({model_name})", file=sys.stderr)
        else:
            result = demo_triage(ticket)
            print("Mode: offline keyword baseline (no API calls)", file=sys.stderr)
        print(result.model_dump_json(indent=2))
        return 0
    except ValueError as err:
        print(f"Input or validation error: {type(err).__name__}", file=sys.stderr)
        return 2
    except Exception as err:
        # Avoid dumping provider responses, request headers or ticket text.
        print(f"Triage failed: {type(err).__name__}. Check model configuration and credentials.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

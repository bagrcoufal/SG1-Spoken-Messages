"""Translate Czech to English locally using the prepared OPUS-MT model."""

from pathlib import Path
import re
import sys

import ctranslate2
import sentencepiece


def main():
    model = Path(sys.argv[1])
    source = sentencepiece.SentencePieceProcessor(model_file=str(model / "source.spm"))
    target = sentencepiece.SentencePieceProcessor(model_file=str(model / "target.spm"))
    translator = ctranslate2.Translator(str(model), device="cpu", compute_type="auto",
                                       intra_threads=2)
    text = sys.stdin.read().strip()
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ])", text)
    tokens = [source.encode(sentence, out_type=str) + ["</s>"] for sentence in sentences]
    results = translator.translate_batch(tokens, beam_size=4, max_decoding_length=128)
    print(" ".join(target.decode(result.hypotheses[0]) for result in results))


if __name__ == "__main__":
    main()

"""Downloads are explicit setup actions, never part of starting a demo or running tests."""

from nous.config import model_dir

MODEL_REPO = "Qwen/Qwen2.5-0.5B-Instruct"
# First-party repository revision verified 2027-01-01; this pins future setup,
# not an assertion that historic reported checks recorded a checkpoint revision.
MODEL_REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"


def download_model() -> None:
    from huggingface_hub import snapshot_download

    snapshot_download(
        repo_id=MODEL_REPO,
        revision=MODEL_REVISION,
        local_dir=model_dir(),
        allow_patterns=["*.json", "*.safetensors", "*.txt", "*.model"],
        max_workers=2,
    )


if __name__ == "__main__":
    download_model()

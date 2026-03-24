# Text to Image Generator

This project runs a Modal-hosted text-to-image API that:

1. Loads the `Tongyi-MAI/Z-Image-Turbo` diffusion model on GPU.
2. Exposes a POST web endpoint with request controls (prompt, size, steps, seed, etc.).
3. Generates PNG images.
4. Uploads generated images to S3.
5. Returns image URL + metadata in JSON.

## Setup analysis

Current architecture in this repo:

1. `app.py` defines a Modal app and class-based GPU worker (`ZImageServer`).
2. Model weights are cached to a Modal Volume mounted at `/models`.
3. Secrets (AWS and optional HF token) are read from Modal/ENV.
4. The API endpoint is a Modal FastAPI endpoint method: `generate_image`.
5. Output image is uploaded to S3 (`images/<uuid>.png`) using `boto3`.

Local Docker usage here is mainly for a reproducible development shell and dependency installation. The actual image generation endpoint is served from Modal infrastructure.

## Deploy instructions

Use this command to deploy the API to Modal:

```bash
modal deploy app.py
```

After deploy:

1. Copy the generated web endpoint URL for `generate_image`.
2. Send `POST` requests with JSON payload.
3. Use the cURL/Postman section below for testing.

## End-to-end system flow

1. Deployment and runtime bootstrap
	- `modal` defines the app, image, GPU runtime, secrets, and web endpoint lifecycle.
	- `fastapi[standard]` powers HTTP request handling via `@modal.fastapi_endpoint`.

2. Input validation and API contract
	- `pydantic` validates incoming JSON fields (`prompt`, `seed`, `width`, etc.) before inference starts.

3. Hugging Face model resolution and loading
	- `diffusers` provides `ZImagePipeline`, the text-to-image pipeline class used by this service.
	- `huggingface-hub` handles model artifact download/auth and cache lookups.
	- `transformers` and `accelerate` support underlying model and runtime operations in the HF stack.
	- `HF_TOKEN` / `HUGGINGFACE_HUB_TOKEN` (optionally from `MODAL_HF_SECRET_NAME`) are used to authenticate HF Hub requests for better limits and faster pulls.

4. GPU inference
	- `torch` executes model operations on CUDA, handles random generator seeding, dtype/device behavior, and inference execution.

5. Image materialization and storage
	- `pillow` is used when saving the generated image object to PNG.
	- `boto3` uploads the PNG to S3 and returns a public URL/key response payload.

6. Auxiliary package note
	- `requests` is listed in dependencies but is not currently used directly in `app.py`.

## How image generation works (step by step after receiving a request)

### Step 1 — Request arrives and is validated

When you send a POST request with a JSON body, Modal forwards it to the `ZImageServer.generate_image()` method. FastAPI (the web framework running behind the scenes) reads the JSON and maps each field to the `Req` Pydantic model. Pydantic checks that every field has the correct type (e.g. `prompt` must be a string, `width` must be an integer). If you left out optional fields like `seed` or `negative_prompt`, their defaults kick in automatically. This step ensures that only clean, valid data reaches the AI model.

### Step 2 — A seed is chosen for randomness control

AI image generation involves randomness — the model starts from random noise and refines it into an image. The **seed** is a number that controls that randomness.

- If you provided a `seed` in your request, that exact number is used.
- If you did not, a random number between 0 and ~4 billion is picked for you.

A PyTorch "generator" object is then created on the GPU and initialized with this seed. Think of it like setting the starting position of a dice roll — **same seed = same starting noise = same output image** (given identical other parameters). This is why the seed is returned in the response: you can reuse it later to reproduce the exact same image.

### Step 3 — Inference settings are finalized

Two important knobs are set before generation begins:

- **`num_inference_steps`** (default: `9`) — How many refinement passes the model makes. Each step takes the noisy image and makes it a little clearer. More steps = more detail, but slower. Think of it like editing a rough sketch: 5 passes gives you a quick draft, 20 passes gives you a polished drawing.

- **`guidance_scale`** (default: `0.0`) — How strictly the model follows your text prompt. At `0.0`, the model generates freely with minimal prompt influence. Higher values (e.g. `3.0`–`7.0`) force the model to stick more closely to what you described, but too high can cause visual artifacts. It is like telling an artist "follow my instructions exactly" vs "use your creative freedom."

### Step 4 — The diffusion pipeline generates the image

This is where the actual AI magic happens. The `ZImagePipeline` (from the `diffusers` library by Hugging Face) runs on the GPU. Here is what happens inside, broken down for beginners:

**4a. Text encoding** — Your `prompt` (e.g. "a tropical beach at sunset") is converted into a list of numbers called an **embedding**. This is done by a **text encoder** (from the `transformers` library). The model does not understand English words directly — it understands numbers. The embedding is a numerical representation of the meaning of your prompt. If you provided a `negative_prompt`, that is also encoded separately so the model knows what to avoid.

**4b. Start from random noise** — The model creates a grid of random numbers (a **latent tensor**) on the GPU. This is like starting with a TV screen full of static. The seed from Step 2 determines exactly what this static looks like.

**4c. Iterative denoising (the core loop)** — The model runs `num_inference_steps` iterations. In each iteration:
- It looks at the current noisy image and the text embedding.
- It predicts what the noise looks like and subtracts a portion of it.
- The image becomes slightly clearer after each step.
- `guidance_scale` controls how much the text embedding influences each denoising step.

This is called **diffusion** — the model learned during training how to reverse the process of adding noise to images. Now it applies that knowledge in reverse: starting from pure noise and gradually arriving at a clean image that matches your description.

All the heavy math (matrix multiplications, attention calculations) is executed by `torch` (PyTorch) on the CUDA GPU. `accelerate` helps manage memory and device placement efficiently.

**4d. VAE decoding** — The denoised result is still in a compressed format called **latent space** (a small grid of numbers, not actual pixels). A **VAE decoder** (Variational Autoencoder) expands this small representation into a full-resolution pixel image. The output is a standard PIL Image object (e.g. 1024x1024 pixels).

### Step 5 — The image is saved to a temporary file

The generated PIL Image is written to a temporary PNG file on disk using `pillow` (the Python imaging library). A temporary directory is created so the file has a clean, isolated location. This file only exists long enough to be uploaded in the next step.

### Step 6 — The image is uploaded to S3

`boto3` (the AWS SDK for Python) creates an S3 client using the AWS credentials stored in the Modal secret. It uploads the temporary PNG file to your S3 bucket under a unique path like `images/550e8400-e29b-41d4-a716-446655440000.png`. A UUID (universally unique identifier) is used as the filename so no two images ever overwrite each other. A public URL for the uploaded file is then constructed.

### Step 7 — The response is returned

The API sends back a JSON response containing:
- `image_s3_key` — the S3 object path (e.g. `images/<uuid>.png`).
- `image_url` — the full public URL you can open in a browser to see your image.
- `seed` — the seed that was used, so you can reproduce this exact image later.
- `model_id` — which AI model generated it (`Tongyi-MAI/Z-Image-Turbo`).

The temporary directory and file are automatically cleaned up after the response is sent.

### Visual summary

```
POST request with prompt
        |
        v
[1] Validate input (Pydantic)
        |
        v
[2] Resolve seed (random or user-provided)
        |
        v
[3] Set inference steps & guidance scale
        |
        v
[4] Run diffusion pipeline on GPU:
        text encoding --> random noise --> denoise N times --> VAE decode
        |
        v
[5] Save PIL Image to temp PNG (Pillow)
        |
        v
[6] Upload PNG to S3 (boto3)
        |
        v
[7] Return JSON { image_url, seed, model_id }
```

## Modal token persistence in Docker

The container is configured with `MODAL_CONFIG_PATH=/home/.modal.toml` so auth is stored in the bind-mounted workspace and survives `docker compose down` / `up`.

Inside the container, run:

```bash
modal token new
```

Then verify:

```bash
cat /home/.modal.toml
```

## Python packages and what each does

### Runtime packages

1. `modal`
	- Core serverless/GPU platform SDK.
	- Used for app definition, image build, secrets, volumes, class lifecycle, and web endpoint.

2. `pydantic`
	- Request schema and validation (`Req` model).
	- Ensures inputs are typed before inference.

3. `fastapi[standard]`
	- Web API framework stack used under Modal's FastAPI endpoint wrapper.
	- Provides request handling and docs support.

4. `boto3`
	- AWS SDK for Python.
	- Uploads generated PNG files to S3.

5. `requests`
	- HTTP client library.
	- Not currently imported in `app.py`, but commonly used for service-to-service calls and response checks.

6. `torch==2.6.0`
	- Tensor runtime powering model inference on GPU.
	- Used for generator seeding and dtype/device operations.

7. `accelerate==1.4.0`
	- Hugging Face acceleration/runtime utilities.
	- Supports efficient model loading and execution patterns.

8. `huggingface-hub`
	- Downloads model artifacts from Hugging Face.
	- Uses `HF_TOKEN`/`HUGGINGFACE_HUB_TOKEN` when required.

9. `pillow==11.1.0`
	- Python Imaging Library fork.
	- Saves generated PIL image object as PNG before upload.

### VCS-based dependencies

10. `git+https://github.com/huggingface/transformers`
	- Transformer model utilities used by ecosystem components.
	- Installed from source head, which may change over time.

11. `git+https://github.com/huggingface/diffusers`
	- Diffusion pipeline library; provides `ZImagePipeline`.
	- Installed from source head; offers newest features with some reproducibility tradeoff.

## Environment variables reference

1. `MODAL_GPU` (default `L40S`): GPU type for Modal worker.
2. `MODAL_S3_SECRET_NAME` (default `ai-text-to-image-aws-secret`): Modal secret name containing AWS credentials.
3. `MODAL_HF_CACHE_VOLUME_NAME` (default `hf-hub-cache`): Modal Volume name for HF cache.
4. `HF_TOKEN` or `HUGGINGFACE_HUB_TOKEN`: Hugging Face access token.
5. `AWS_S3_BUCKET_NAME`: destination bucket for generated images.
6. `MODAL_CONFIG_PATH`: local Docker token file path (`/home/.modal.toml`).

## Request and response contract

### POST body

```json
{
  "prompt": "A cinematic sunrise over futuristic Colombo skyline",
  "negative_prompt": "low quality, blurry, distorted",
  "width": 1024,
  "height": 1024,
  "num_inference_steps": 9,
  "guidance_scale": 0.0,
  "seed": 42
}
```

### Payload input meanings

1. `prompt`
	- Main generation instruction.
	- Required string.

2. `negative_prompt`
	- Unwanted attributes to suppress (for example: blurry, watermark, text).
	- Optional string.
	- Note: with `guidance_scale: 0.0`, this may have weak or no practical effect.

3. `width`
	- Output image width in pixels.
	- Optional integer (default: `1024`).

4. `height`
	- Output image height in pixels.
	- Optional integer (default: `1024`).

5. `num_inference_steps`
	- Number of denoising steps.
	- Optional integer (default: `9`).
	- Higher usually improves detail but increases latency/cost.

6. `guidance_scale`
	- Strength of prompt conditioning.
	- Optional float (default: `0.0`).
	- Higher can improve adherence but may over-constrain results.

7. `seed`
	- Random seed for reproducibility.
	- Optional integer.
	- If omitted, a random 32-bit seed is generated.
	- Same prompt + same params + same seed tends to reproduce similar outputs.

### Response body

```json
{
  "image_s3_key": "images/uuid.png",
  "image_url": "https://<bucket>.s3.amazonaws.com/images/uuid.png",
  "seed": 42,
  "model_id": "Tongyi-MAI/Z-Image-Turbo"
}
```

## cURL request for Postman (Generate Image)

Replace `<YOUR_MODAL_ENDPOINT_URL>` with your deployed Modal endpoint URL for `generate_image`.

You can get the endpoint URL by deploying and copying the printed web endpoint:

```bash
modal deploy app.py
```

```bash
curl --location '<YOUR_MODAL_ENDPOINT_URL>' \
  --header 'Content-Type: application/json' \
  --data '{
	 "prompt": "A photorealistic tropical beach at golden hour, ultra detailed",
	 "negative_prompt": "blurry, low quality, watermark, text",
	 "width": 1024,
	 "height": 1024,
	 "num_inference_steps": 9,
	 "guidance_scale": 0.0,
	 "seed": 12345
  }'
```

Postman usage:

1. Open Postman.
2. Click Import.
3. Paste the cURL command above.
4. Send request.

## Study notes (important for learning and maintenance)

1. Determinism and seeds
	- Same prompt + params + seed tends to produce reproducible outputs, but library/model updates can still shift results.

2. Quality/performance tuning
	- `num_inference_steps`: higher improves detail but increases latency.
	- `guidance_scale`: controls prompt adherence; very high values can over-constrain output.

3. Cost awareness
	- GPU type (`MODAL_GPU`) strongly impacts both speed and cost.
	- Keep `scaledown_window` balanced to avoid excessive cold starts while limiting idle cost.

4. Reproducibility risk
	- Installing `diffusers` and `transformers` from GitHub HEAD can introduce breaking changes.
	- For production stability, pin to tagged versions/commits.

5. Storage strategy
	- Modal Volume caches model downloads to reduce repeated startup cost.
	- S3 object keys use UUIDs to avoid collisions.

6. Security
	- Keep `.modal.toml` and secrets out of git.
	- Prefer least-privilege IAM for the S3 upload credentials.

## Runtime log guide (what your latest logs mean)

1. `Warning: You are sending unauthenticated requests to the HF Hub...`
	- Meaning: model files are downloading without a Hugging Face token.
	- Impact: lower rate limits and potentially slower downloads.
	- Fix:
	  1. Create a Modal secret that contains your HF token.
	  2. Configure `MODAL_HF_SECRET_NAME` to that secret name.

Example:

```bash
modal secret create hf-hub-secret HF_TOKEN=hf_xxx
```

Then set env before deploy/run:

```bash
export MODAL_HF_SECRET_NAME=hf-hub-secret
modal deploy app.py
```

2. `Fetching 18 files...` / `Loading checkpoint shards...` / `Loading pipeline components...`
	- Meaning: normal first-time cold start model download and initialization.
	- Impact: first request is slow; later requests are faster due to `/models` cache volume.

3. `GET / -> 405 Method Not Allowed`
	- Meaning: endpoint only accepts `POST`, but a browser or health check sent `GET`.
	- This is expected behavior for your current API design.
	- Use POST with JSON body (see cURL section).

## Requirements usage audit

Based on the current implementation in `app.py`:

1. Directly used in code path
	- `modal`
	- `pydantic`
	- `boto3`
	- `torch`
	- `diffusers` (via `ZImagePipeline`)
	- `pillow` (image save path from generated PIL image)

2. Used indirectly / framework support
	- `fastapi[standard]` (used under Modal FastAPI endpoint integration)
	- `huggingface-hub` (model download/auth path)
	- `accelerate` (runtime support in HF stack)
	- `transformers` (ecosystem dependency path, often pulled/used by diffusion stack)

3. Currently not used directly in `app.py`
	- `requests`

Note on auth-related packages:

1. `huggingface-hub` is used through Diffusers/HF model download flow.
2. `HF_TOKEN`/`HUGGINGFACE_HUB_TOKEN` can now be injected via optional `MODAL_HF_SECRET_NAME` in `app.py`.

## Local commands

```bash
make up
make shell
make log
make down
```
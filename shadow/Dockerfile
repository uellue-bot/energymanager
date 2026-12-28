# The shadow run (shadow.py). Built from the repository's root, since it uses the house model
# (tools/house_model) and the headroom's battery simulation (archive). jax on the CPU only;
# versions pinned, current on 2026-12-10 (design decision 1).
FROM python:3.15-slim-trixie

RUN pip install --no-cache-dir jax==0.12.1 jaxlib==0.12.1 numpy==2.5.5
RUN useradd --uid 1000 --create-home planner
COPY tools/house_model/costs.py tools/house_model/extract_inputs.py tools/house_model/house.py \
     tools/house_model/inputs.py tools/house_model/plan.py tools/house_model/unit.py \
     tools/house_model/unit_model.py tools/house_model/plan_costs.toml tools/house_model/house_fit.toml \
     tools/house_model/house_fit_refit.toml /app/tools/house_model/
COPY archive/forecast_archive.py archive/headroom.py /app/archive/
COPY shadow/shadow.py shadow/efficiency.py /app/shadow/
# The research governor runs from the same image (compose service governor).
COPY governor/governor.py governor/saving.py governor/writer.py /app/governor/
USER planner
ENV PYTHONUNBUFFERED=1 JAX_PLATFORMS=cpu
CMD ["python3", "-I", "/app/shadow/shadow.py"]

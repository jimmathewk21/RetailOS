import math
from itertools import groupby
from random import Random
from statistics import mean, median, pstdev


HORIZONS = (7, 14, 30)
METHODS = ("seasonal_naive", "moving_average", "historical_average", "lag_ridge", "small_forest")
FOREST_SEED = 173
FOREST_TREES = 5
FOREST_DEPTH = 3


def known(values):
    return [value for value in values if value is not None]


def errors(actual, predicted):
    if not actual:
        return None
    absolute = sum(abs(a - p) for a, p in zip(actual, predicted))
    total = sum(abs(a) for a in actual)
    return {"samples": len(actual), "mae": round(absolute / len(actual), 4),
            "rmse": round(math.sqrt(mean([(a - p) ** 2 for a, p in zip(actual, predicted)])), 4),
            "wape": round(absolute / total, 4) if total else None}


def forecast_windows(length, horizon):
    block = max(21, horizon + 12)
    if length - block * 2 < 35:
        return (), ()

    def origins(lower, upper):
        width = upper - lower - horizon
        return sorted({lower + width * step // 4 for step in range(5)})

    return origins(length - block * 2, length - block), origins(length - block, length)


def lag_features(values, weekday):
    recent = known(values[-7:])
    if len(values) < 7 or len(recent) < 3:
        return None
    avg = mean(recent)
    angle = 2 * math.pi * weekday / 7
    return [1, values[-1] if values[-1] is not None else avg,
            values[-7] if values[-7] is not None else avg, avg, math.sin(angle), math.cos(angle)]


def lag_samples(history):
    demand = [day.demand for day in history]
    samples = []
    for index, day in enumerate(history):
        if day.demand is not None:
            features = lag_features(demand[max(0, index - 7):index], day.date.weekday())
            if features:
                samples.append((features, day.demand))
    return samples


def forest_fit(samples):
    if len(samples) < 35:
        return None
    rng = Random(FOREST_SEED)

    def grow(rows, depth):
        average = mean(row[1] for row in rows)
        if depth == 0 or len(rows) < 12:
            return average
        best = 0, None
        total = sum(row[1] for row in rows)
        for column in rng.sample(range(1, len(rows[0][0])), 3):
            ordered = sorted(rows, key=lambda row: row[0][column])
            left = 0
            for index, (features, target) in enumerate(ordered[:-1], 1):
                left += target
                if index < 6 or len(rows) - index < 6 or features[column] == ordered[index][0][column]:
                    continue
                right = total - left
                gain = left ** 2 / index + right ** 2 / (len(rows) - index) - total ** 2 / len(rows)
                if gain > best[0] + 1e-9:
                    best = gain, (column, features[column], ordered[:index], ordered[index:])
        if best[1] is None:
            return average
        column, boundary, left, right = best[1]
        return column, boundary, grow(left, depth - 1), grow(right, depth - 1)

    return [grow(rng.choices(samples, k=len(samples)), FOREST_DEPTH) for _ in range(FOREST_TREES)]


def tree_value(tree, features):
    while isinstance(tree, tuple):
        column, threshold, left, right = tree
        tree = left if features[column] <= threshold else right
    return tree


def ridge_fit(samples):
    if len(samples) < 20:
        return None
    size = len(samples[0][0])
    matrix = [[0.0] * (size + 1) for _ in range(size)]
    for x, y in samples:
        for i in range(size):
            for j in range(size):
                matrix[i][j] += x[i] * x[j]
            matrix[i][-1] += x[i] * y
    for i in range(1, size):
        matrix[i][i] += 2.0
    for i in range(size):
        pivot = max(range(i, size), key=lambda row: abs(matrix[row][i]))
        matrix[i], matrix[pivot] = matrix[pivot], matrix[i]
        scale = matrix[i][i]
        matrix[i] = [value / scale for value in matrix[i]]
        for j in range(size):
            if j != i:
                factor = matrix[j][i]
                matrix[j] = [a - factor * b for a, b in zip(matrix[j], matrix[i])]
    return [row[-1] for row in matrix]


def forecast(method, history, horizon):
    values = [day.demand for day in history]
    recent = known(values[-28:])
    if len(recent) < 14:
        return None, None
    baseline = mean(known(values[-14:]) or recent)
    fitted = (ridge_fit(lag_samples(history)) if method == "lag_ridge"
              else forest_fit(lag_samples(history)) if method == "small_forest" else None)
    if method in ("lag_ridge", "small_forest") and (not fitted or not lag_features(values, 0)):
        return None, None
    historical = mean(known(values))
    limit = max(1, max(recent) * 2)
    result = []
    for step in range(horizon):
        if method == "moving_average":
            value = baseline
        elif method == "historical_average":
            value = historical
        elif method == "seasonal_naive":
            value = values[-7] if values[-7] is not None else baseline
        else:
            weekday = (history[-1].date.weekday() + step + 1) % 7
            features = lag_features(values, weekday)
            value = (mean(tree_value(tree, features) for tree in fitted) if method == "small_forest"
                     else sum(x * b for x, b in zip(features, fitted))) if features else baseline
            value = min(limit, max(0, value))
        result.append(round(value, 4))
        values.append(value)
    return result, fitted if method == "lag_ridge" else None


def evaluate_forecast(days, horizon, origins):
    outcomes = {method: {"actual": [], "predicted": [], "origins": 0} for method in METHODS}
    for origin in origins:
        actual = [day.demand for day in days[origin:origin + horizon]]
        if len(known(actual)) < (horizon + 1) // 2:
            continue
        for method in METHODS:
            predicted, _ = forecast(method, days[:origin], horizon)
            if predicted is None:
                continue
            outcomes[method]["origins"] += 1
            for a, p in zip(actual, predicted):
                if a is not None:
                    outcomes[method]["actual"].append(a)
                    outcomes[method]["predicted"].append(p)
    return {name: {**score, "origins": result["origins"]}
            for name, result in outcomes.items()
            if (score := errors(result["actual"], result["predicted"])) is not None}


def train_forecast(days, horizon):
    validation, test = forecast_windows(len(days), horizon)
    compared = evaluate_forecast(days, horizon, validation)
    # The holdout is reported only. Candidate selection never consults it.
    common = compared.get("moving_average", {}).get("samples", 0)
    eligible = [name for name in METHODS if common and name in compared and
                compared[name]["samples"] == common and compared[name]["origins"] >= 2]
    selected = min(eligible, key=lambda name: compared[name]["mae"]) if eligible else None
    heldout = evaluate_forecast(days, horizon, test) if selected else {}
    if selected is None:
        if horizon != 7:
            return {"state": "unavailable", "reason": "Insufficient chronological forecast validation"}
        selected = "moving_average"
    predicted, coefficients = forecast(selected, days, horizon)
    if predicted is None:
        return {"state": "unavailable", "reason": "Fewer than 14 usable recent days or insufficient model inputs"}
    def compared_days(origins):
        return [days[origins[0]].date.isoformat(), days[origins[-1] + horizon - 1].date.isoformat()] if origins else []
    return {
        "state": "evaluated" if eligible else "fallback", "method": selected,
        "validation": compared, "holdout": heldout, "daily": predicted, "coefficients": coefficients,
        "validation_dates": compared_days(validation) if compared else [],
        "holdout_dates": compared_days(test) if heldout else [],
        "selection_mae": compared[selected]["mae"] if eligible else None,
    }


def risk_features(days):
    if len(days) < 14 or days[-1].stock is None:
        return None
    latest = days[-14:]
    demand = known([d.demand for d in latest])
    if len(demand) < 5:
        return None
    return [math.log1p(days[-1].stock), math.log1p(mean(demand)),
            sum(d.stocked_out is True for d in latest) / 14,
            math.log1p(sum(d.replenished for d in latest)),
            math.sin(days[-1].date.weekday() * 2 * math.pi / 7),
            math.cos(days[-1].date.weekday() * 2 * math.pi / 7)]


def labeled_stockouts(days, horizon=3):
    result = []
    for end in range(14, len(days) - horizon + 1):
        x = risk_features(days[:end])
        outcomes = [day.stocked_out for day in days[end:end + horizon]]
        if x is not None and all(label is not None for label in outcomes):
            result.append((end, x, int(any(outcomes))))
    return result


def classification_split(days):
    boundary = len(days) * 3 // 4
    labeled = labeled_stockouts(days)
    return ([row for row in labeled if row[0] + 3 <= boundary],
            [row for row in labeled if row[0] >= boundary])


def prevalence(labels):
    count = sum(labels)
    return {"samples": len(labels), "positives": count, "prevalence": round(count / len(labels), 4) if labels else None}


def score(model, features):
    scaled = [(v - m) / s for v, m, s in zip(features, model["means"], model["scales"])]
    z = max(-35, min(35, model["weights"][0] + sum(w * x for w, x in zip(model["weights"][1:], scaled))))
    return 1 / (1 + math.exp(-z))


def train_risk(days, stock, projected):
    train, test = classification_split(days)
    train_labels, test_labels = [r[2] for r in train], [r[2] for r in test]
    info = {"train": prevalence(train_labels), "holdout": prevalence(test_labels)}
    latest = risk_features(days)
    if (latest is None or min(sum(train_labels), len(train_labels) - sum(train_labels)) < 8 or
            min(sum(test_labels), len(test_labels) - sum(test_labels)) < 4):
        level = ("high" if stock == 0 else "unavailable" if projected is None else
                 "high" if projected >= stock else "medium" if projected * 1.5 >= stock else "low")
        return {**info, "method": "stock_vs_three_day_demand", "level": level, "score": None,
                "explanation": "Insufficient observed outcomes for a classifier. Compares current stock with three-day demand."}
    columns = list(zip(*(x for _, x, _ in train)))
    model = {"means": [mean(col) for col in columns], "scales": [pstdev(col) or 1 for col in columns],
             "weights": [0.0] * (len(columns) + 1)}
    weights = model["weights"]
    scaled = [([1, *((v - m) / s for v, m, s in zip(x, model["means"], model["scales"]))], y)
              for _, x, y in train]
    positives = sum(train_labels)
    class_weights = [len(train) / (2 * (len(train) - positives)), len(train) / (2 * positives)]
    for _ in range(100):
        gradient = [0.0] * len(weights)
        for x, y in scaled:
            z = max(-35, min(35, sum(a * b for a, b in zip(weights, x))))
            factor = (1 / (1 + math.exp(-z)) - y) * class_weights[y]
            for i, v in enumerate(x):
                gradient[i] += factor * v
        for i in range(len(weights)):
            weights[i] -= .15 * (gradient[i] / len(train) + (.02 * weights[i] if i else 0))
    scores = [score(model, row[1]) for row in test]
    predictions = [value >= .5 for value in scores]
    tp = sum(p and y for p, y in zip(predictions, test_labels))
    fp = sum(p and not y for p, y in zip(predictions, test_labels))
    fn = sum(not p and y for p, y in zip(predictions, test_labels))
    tn = len(test) - tp - fp - fn
    ranked = sorted(zip(scores, test_labels), reverse=True)
    seen = hits = 0
    average_precision = 0.0
    for _, group in groupby(ranked, key=lambda row: row[0]):
        labels = [label for _, label in group]
        seen += len(labels)
        hits += sum(labels)
        average_precision += sum(labels) * hits / seen
    info["holdout"].update({"tp": tp, "fp": fp, "fn": fn, "tn": tn,
                           "average_precision": round(average_precision / sum(test_labels), 4),
                           "precision": round(tp / (tp + fp), 4) if tp + fp else None,
                           "recall": round(tp / (tp + fn), 4),
                           "f1": round(2 * tp / (2 * tp + fp + fn), 4),
                           "balanced_accuracy": round((tp / (tp + fn) + tn / (tn + fp)) / 2, 4)})
    latest_score = score(model, latest)
    return {**info, "method": "balanced_logistic", "score": round(latest_score, 4),
            "level": "high" if stock == 0 or latest_score >= .5 else "medium" if latest_score >= .3 else "low",
            "explanation": ("Published stock is already zero. " if stock == 0 else "") +
                           "Uncalibrated three-day score based on the last complete day's features.",
            "model": model}


def anomalies(days):
    observations = []
    compared = 0
    for i in range(max(0, len(days) - 14), len(days)):
        observed = days[i]
        if observed.revenue is None:
            continue
        sample = [d.revenue for d in days[max(0, i - 56):i]
                  if d.date.weekday() == observed.date.weekday() and d.revenue is not None]
        if len(sample) < 4:
            continue
        compared += 1
        expected = median(sample)
        width = max(3 * 1.4826 * median([abs(x - expected) for x in sample]), .3 * expected, 1)
        if abs(observed.revenue - expected) > width:
            observations.append({"date": observed.date.isoformat(), "observed_minor": observed.revenue,
                                 "baseline_minor": expected, "lower_minor": max(0, round(expected - width)),
                                 "upper_minor": round(expected + width), "deviation_minor": observed.revenue - expected,
                                 "baseline_samples": len(sample),
                                 "explanation": "Outside a robust range based on earlier occurrences of this weekday."})
    return {"state": "available" if compared else "insufficient", "days_compared": compared,
            "observations": observations[::-1]}

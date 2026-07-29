# Notes on Group LASSO for Village Data

> PLACEHOLDER POST -- written to exercise the build, safe to delete.

Working through **Group LASSO** on the [PODES](https://www.bps.go.id/) village
dataset, and writing down what the penalty term actually does to correlated
predictors before I forget it again.

## Setup

```r
library(grpreg)
fit <- grpreg(X, y, group, penalty = "grLasso")
```

The code block above sits after the excerpt, so it is skipped.

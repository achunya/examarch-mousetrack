# Expected output of scripts/reproduce.sh (2026-12-14; two clean runs gave byte-identical output files; the final model hashes equal the model frozen on 2026-12-12 06:20 UTC before the test group was recorded)

## C scorer vs scikit-learn
rows 3697
max_abs_diff 5.000e-13

## RQ1 genuine (LOPO)
  "participants": 47,
  "windows": 3697,
  "windows_per_participant_train": 48,
  "flagged_sessions": 2,
  "session_fpr": 0.0425531914893617,
  "session_fpr_wilson95": [
    0.012,
    0.142
  "mean_window_exceed": 0.0483
}

## RQ1 round-1 model on round-3 students
threshold 0.571672; flagged 3 of 20

## Independent test (model on all genuine users)
dd8976a2eedb2de3839fbf96c42028be94387a4da556fdf1112ae8f6aab8ed35  final_model/if_model.txt
bb45c25434307f04318cb2487d0345786e3fe75a4fa2c9e21a2f93feda337c00  final_model/threshold.txt
threshold 0.576526; flagged 0 of 8

## RQ2/RQ3 attacks
iforest: threshold 0.5765, genuine flagged 2/47 (Wilson (0.012, 0.142))
  L1 : detected 5/5 (Wilson (0.566, 1.0)), session AUC 1.0, window AUC 0.996, window TPR at 5% window FPR 1.0
  L2 : detected 4/5 (Wilson (0.376, 0.964)), session AUC 0.974, window AUC 0.94, window TPR at 5% window FPR 0.563
  L3 : detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.923, window AUC 0.838, window TPR at 5% window FPR 0.227
  remote: detected 11/11 (Wilson (0.741, 1.0)), session AUC 1.0, window AUC 0.985, window TPR at 5% window FPR 0.967
  replay: detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.379, window AUC 0.524, window TPR at 5% window FPR 0.023
  all: detected 20/31 (Wilson (0.469, 0.789)), session AUC 0.883, window AUC 0.852, window TPR at 5% window FPR 0.586
ocsvm: threshold -1.3609, genuine flagged 2/47 (Wilson (0.012, 0.142))
  L1 : detected 5/5 (Wilson (0.566, 1.0)), session AUC 1.0, window AUC 0.994, window TPR at 5% window FPR 1.0
  L2 : detected 5/5 (Wilson (0.566, 1.0)), session AUC 1.0, window AUC 0.894, window TPR at 5% window FPR 0.461
  L3 : detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.711, window AUC 0.765, window TPR at 5% window FPR 0.123
  remote: detected 11/11 (Wilson (0.741, 1.0)), session AUC 1.0, window AUC 0.999, window TPR at 5% window FPR 0.998
  replay: detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.451, window AUC 0.575, window TPR at 5% window FPR 0.061
  all: detected 21/31 (Wilson (0.501, 0.814)), session AUC 0.865, window AUC 0.852, window TPR at 5% window FPR 0.579
lof: threshold 2.545, genuine flagged 2/47 (Wilson (0.012, 0.142))
  L1 : detected 5/5 (Wilson (0.566, 1.0)), session AUC 0.979, window AUC 0.992, window TPR at 5% window FPR 1.0
  L2 : detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.906, window AUC 0.912, window TPR at 5% window FPR 0.449
  L3 : detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.677, window AUC 0.838, window TPR at 5% window FPR 0.15
  remote: detected 11/11 (Wilson (0.741, 1.0)), session AUC 1.0, window AUC 0.999, window TPR at 5% window FPR 1.0
  replay: detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.455, window AUC 0.549, window TPR at 5% window FPR 0.043
  all: detected 16/31 (Wilson (0.348, 0.68)), session AUC 0.841, window AUC 0.86, window TPR at 5% window FPR 0.579

## ablation_timing
iforest: threshold 0.5649, genuine flagged 2/47 (Wilson (0.012, 0.142))
  L1 : detected 5/5 (Wilson (0.566, 1.0)), session AUC 1.0, window AUC 0.989, window TPR at 5% window FPR 1.0
  L2 : detected 4/5 (Wilson (0.376, 0.964)), session AUC 0.979, window AUC 0.912, window TPR at 5% window FPR 0.461
  L3 : detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.889, window AUC 0.814, window TPR at 5% window FPR 0.162
  remote: detected 11/11 (Wilson (0.741, 1.0)), session AUC 1.0, window AUC 0.952, window TPR at 5% window FPR 0.658

## ablation_timing_steps
iforest: threshold 0.5685, genuine flagged 2/47 (Wilson (0.012, 0.142))
  L1 : detected 5/5 (Wilson (0.566, 1.0)), session AUC 1.0, window AUC 0.994, window TPR at 5% window FPR 1.0
  L2 : detected 4/5 (Wilson (0.376, 0.964)), session AUC 0.983, window AUC 0.908, window TPR at 5% window FPR 0.479
  L3 : detected 0/5 (Wilson (0.0, 0.434)), session AUC 0.855, window AUC 0.798, window TPR at 5% window FPR 0.154
  remote: detected 6/11 (Wilson (0.28, 0.787)), session AUC 0.973, window AUC 0.866, window TPR at 5% window FPR 0.349

## touchpad
iforest: threshold 0.5765, genuine flagged 2/47 (Wilson (0.012, 0.142))
  touchpad: detected 5/5 (Wilson (0.566, 1.0)), session AUC 1.0, window AUC 0.995, window TPR at 5% window FPR 0.995
ocsvm: threshold -1.3609, genuine flagged 2/47 (Wilson (0.012, 0.142))
  touchpad: detected 5/5 (Wilson (0.566, 1.0)), session AUC 1.0, window AUC 0.999, window TPR at 5% window FPR 1.0
lof: threshold 2.545, genuine flagged 2/47 (Wilson (0.012, 0.142))
  touchpad: detected 5/5 (Wilson (0.566, 1.0)), session AUC 1.0, window AUC 0.999, window TPR at 5% window FPR 1.0

## test_group
iforest: threshold 0.5765, genuine flagged 2/47 (Wilson (0.012, 0.142))
  test: detected 0/8 (Wilson (0.0, 0.324)), session AUC 0.63, window AUC 0.533, window TPR at 5% window FPR 0.049
ocsvm: threshold -1.3609, genuine flagged 2/47 (Wilson (0.012, 0.142))
  test: detected 0/8 (Wilson (0.0, 0.324)), session AUC 0.572, window AUC 0.523, window TPR at 5% window FPR 0.057
lof: threshold 2.545, genuine flagged 2/47 (Wilson (0.012, 0.142))
  test: detected 0/8 (Wilson (0.0, 0.324)), session AUC 0.423, window AUC 0.517, window TPR at 5% window FPR 0.048

## adaptive_lin
iforest: threshold 0.5765, genuine flagged 2/47 (Wilson (0.012, 0.142))
  remote: detected 1/11 (Wilson (0.016, 0.377)), session AUC 0.911, window AUC 0.783, window TPR at 5% window FPR 0.24

## adaptive_pchip
iforest: threshold 0.5765, genuine flagged 2/47 (Wilson (0.012, 0.142))
  remote: detected 2/11 (Wilson (0.051, 0.477)), session AUC 0.928, window AUC 0.81, window TPR at 5% window FPR 0.292

## adaptive_jit
iforest: threshold 0.5765, genuine flagged 2/47 (Wilson (0.012, 0.142))
  remote: detected 3/11 (Wilson (0.097, 0.566)), session AUC 0.942, window AUC 0.84, window TPR at 5% window FPR 0.356

## adaptive_pchip_no_rhythm
iforest: threshold 0.6115, genuine flagged 2/47 (Wilson (0.012, 0.142))
  remote: detected 1/11 (Wilson (0.016, 0.377)), session AUC 0.855, window AUC 0.798, window TPR at 5% window FPR 0.213

## Remote by order
Genuine sessions (median of session medians):
click_rate        0.2
stroke_rate       1.0
speed_median    190.9

Remote sessions:
       click_rate  stroke_rate  speed_median                                     order  speed_pct_of_genuine
label                                                                                                       
r_01          0.6          1.4       248.175                          author (insider)                91.489
r_02          0.4          1.2       190.303                          author (insider)                48.936
r_03          0.4          1.3       219.870          remote after own genuine session                78.723
r_04          0.8          1.2       212.542          remote after own genuine session                72.340
r_05          0.8          1.2       238.560          remote after own genuine session                87.234
r_06          0.2          1.0       121.209         remote before own genuine session                 6.383
r_07          0.4          1.4       169.326         remote before own genuine session                31.915
r_08          0.3          1.0       105.633         remote before own genuine session                 0.000
r_09          0.2          1.2       114.659  remote 25 days after own genuine session                 2.128
r_10          0.2          1.0       126.936         remote before own genuine session                 6.383
r_11          0.4          1.0        83.299         remote before own genuine session                 0.000

Remote by order (median of session medians):
                                          click_rate  stroke_rate  speed_median
order                                                                          
author (insider)                                 0.5          1.3       219.239
remote 25 days after own genuine session         0.2          1.2       114.659
remote after own genuine session                 0.8          1.2       219.870
remote before own genuine session                0.3          1.0       121.209

## Interval rule (no ML)
interval rule: threshold 2.0470 ms (from 47 genuine sessions, alpha 0.05)
  genuine medians: 1.019-2.975 ms; LOPO flagged 2/47; in-sample flagged 1/47
  test             flagged 0/8   median range 1.033-2.035 ms   
  touchpad         flagged 5/5   median range 7.231-7.261 ms   tch01 tch02 tch03 tch04 tch05
  L1               flagged 0/5   median range 1.994-1.996 ms   
  L2               flagged 0/5   median range 1.001-1.001 ms   
  L3               flagged 0/5   median range 1.001-1.001 ms   
  replay           flagged 0/5   median range 1.926-1.998 ms   
  remote           flagged 11/11   median range 16.497-17.007 ms   r_01 r_02 r_03 r_04 r_05 r_06 r_07 r_08 r_09 r_10 r_11
  adaptive_lin     flagged 4/11   median range 1.000-3.000 ms   r_06 r_08 r_10 r_11
  adaptive_pchip   flagged 2/11   median range 1.000-3.000 ms   r_08 r_10
  adaptive_jit     flagged 5/11   median range 1.193-2.920 ms   r_06 r_08 r_09 r_10 r_11

## Sensitivity
Isolation Forest AUC: pooled (as in the paper) vs. within each fold (same model), mean over folds
group            session pooled  per fold  window pooled  per fold
L1                        1.000     1.000          0.996     0.997
L2                        0.974     0.983          0.940     0.942
L3                        0.923     0.945          0.838     0.840
remote                    1.000     1.000          0.985     0.986
lin                       0.911     0.919          0.783     0.782
pchip                     0.928     0.928          0.810     0.810
jit                       0.942     0.952          0.840     0.840
largest difference: 0.021
  L1               frozen model flagged 5/5
  L2               frozen model flagged 4/5
  L3               frozen model flagged 1/5
  adaptive_jit     frozen model flagged 3/11
  adaptive_lin     frozen model flagged 2/11
  adaptive_pchip   frozen model flagged 2/11
  remote           frozen model flagged 11/11

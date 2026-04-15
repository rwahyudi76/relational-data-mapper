# Transformation Reference

Complete reference for all built-in transformation functions in RDM.

## String Transformations

| Transform | Description | Parameters | Example |
|---|---|---|---|
| `uppercase` | Convert to uppercase | — | `hello` -> `HELLO` |
| `lowercase` | Convert to lowercase | — | `HELLO` -> `hello` |
| `trim` | Remove leading/trailing whitespace | — | `  hi  ` -> `hi` |
| `trim_left` | Remove leading whitespace | — | `  hi` -> `hi` |
| `trim_right` | Remove trailing whitespace | — | `hi  ` -> `hi` |
| `pad_left` | Pad with character on left | `length`, `char` | `42` -> `00042` |
| `pad_right` | Pad with character on right | `length`, `char` | `42` -> `42000` |
| `truncate` | Limit string length | `max_length` | `Hello World` -> `Hello` |
| `regex_replace` | Replace using regex | `pattern`, `replacement` | Custom pattern |
| `split` | Split and take element | `delimiter`, `index` | `a;b;c` @ index 1 -> `b` |
| `concatenate` | Join multiple values | `separator` | `[John, Doe]` -> `John Doe` |
| `substring` | Extract substring | `start`, `end` | `Hello` [0:3] -> `Hel` |
| `replace` | Simple string replace | `old`, `new` | `a-b` -> `a_b` |
| `slug` | URL-safe slug | — | `Hello World!` -> `hello-world` |

## Numeric Transformations

| Transform | Description | Parameters | Example |
|---|---|---|---|
| `to_integer` | Convert to integer | — | `"42"` -> `42` |
| `to_float` | Convert to float | — | `"3.14"` -> `3.14` |
| `round` | Round to N decimals | `decimals` | `3.14159` -> `3.14` |
| `ceil` | Round up | — | `3.2` -> `4` |
| `floor` | Round down | — | `3.8` -> `3` |
| `abs` | Absolute value | — | `-5` -> `5` |
| `clamp` | Limit to range | `min`, `max` | `150` clamped to [0,100] -> `100` |
| `to_boolean` | Convert to boolean | — | `"yes"` -> `true` |

## Date Transformations

| Transform | Description | Parameters | Example |
|---|---|---|---|
| `parse_date` | Parse date string | `format` | `"06/15/2025"` -> datetime |
| `format_date` | Format datetime | `format` | datetime -> `"2025-06-15"` |
| `extract_date_part` | Extract part | `part` (year/month/day/hour) | datetime -> `2025` |
| `date_add` | Add time delta | `days`/`hours`/`minutes` | +30 days |
| `date_diff` | Difference between dates | `unit` (days/hours) | date1 - date2 -> 30 |
| `to_timestamp` | Convert to Unix timestamp | — | datetime -> `1750000000` |
| `from_timestamp` | Unix timestamp to datetime | — | `1750000000` -> datetime |
| `timezone_convert` | Convert timezone | `from_tz`, `to_tz` | UTC -> US/Eastern |

## Masking Transformations

| Transform | Description | Parameters | Example |
|---|---|---|---|
| `mask_email` | Mask email address | — | `alice@ex.com` -> `a****@ex.com` |
| `mask_phone` | Mask phone number | — | `555-123-4567` -> `555-***-****` |
| `mask_credit_card` | Mask credit card | — | `4111...1111` -> `****...1111` |
| `mask_ssn` | Mask SSN | — | `123-45-6789` -> `***-**-6789` |
| `hash_sha256` | SHA-256 hash | — | Irreversible hash |
| `hash_md5` | MD5 hash | — | Irreversible hash |
| `redact` | Replace with [REDACTED] | — | Any value -> `[REDACTED]` |

## Validation Transformations

| Transform | Description | Parameters | Example |
|---|---|---|---|
| `validate_email` | Validate email format | — | Returns value or null |
| `validate_url` | Validate URL format | — | Returns value or null |
| `validate_regex` | Match against pattern | `pattern` | Pass/fail |
| `validate_range` | Check numeric range | `min`, `max` | 0-100 |
| `validate_length` | Check string length | `min`, `max` | 1-255 chars |
| `validate_not_null` | Ensure non-null | — | Fail if null |

## Conditional Transformations

| Transform | Description | Parameters | Example |
|---|---|---|---|
| `default_value` | Use default when null | `default` | null -> `"N/A"` |
| `coalesce` | First non-null value | — | [null, "", "a"] -> `"a"` |
| `if_null` | Conditional on null | `then`, `else` | null -> then value |
| `if_empty` | Conditional on empty | `then`, `else` | `""` -> then value |
| `map_values` | Map discrete values | `mapping` | `{M: Male, F: Female}` |
| `case_when` | Multiple conditions | `conditions` | SQL CASE WHEN equivalent |

## Lookup Transformations

| Transform | Description | Parameters |
|---|---|---|
| `lookup` | Look up value from another table | `table`, `key_column`, `value_column` |
| `foreign_key_resolve` | Resolve FK by natural key | `target_table`, `match_column` |

## Computed Transformations

| Transform | Description | Parameters |
|---|---|---|
| `expression` | Evaluate a Python expression | `expr` (e.g., `row['a'] + row['b']`) |
| `template` | String template | `template` (e.g., `{first} {last}`) |
| `custom_script` | Run custom Python function | `function_name` |

## Chaining Transforms

Apply multiple transforms in sequence:

```yaml
columns:
  - source: raw_name
    target: name
    transforms:
      - type: trim
      - type: uppercase
      - type: truncate
        params:
          max_length: 100
```

Transforms execute in order: trim first, then uppercase, then truncate.

## NULL Handling

By default, transforms return `None` when the input is `None`. Override with:

- `default_value` transform to provide a fallback
- `treat_empty_as_null: true` to treat empty strings as NULL
- `skip_if_null: true` to skip the entire row

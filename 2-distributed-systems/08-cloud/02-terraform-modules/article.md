deep: true

---

# Terraform modules and environments

This is a deep dive: it builds on [Infrastructure as code with Terraform](info:terraform) and shows how teams organize Terraform once there's more than one environment and more than one person. You can skip it and continue with [Cloud networks](info:vpcs).

Once the same database, security group, and alarms have been copied into three configurations, it's time to extract them, just as you'd extract a function: inputs in, resources out, reused everywhere. A Terraform **module** is that function for infrastructure. And just as you deploy the same service to staging and production with different settings, you need several **environments** built from the same code, without copying it and watching the copies drift apart.

As in the rest of this chapter, nothing here was applied to a real cloud account. The module test near the end needs no account, though, and it was run.

## A module is a directory

Any directory of `.tf` files is a module. The one you run `terraform` in is the **root module**; others are **child modules** it calls. Here's the exports bucket from [the first article](info:terraform) turned into a module, in `modules/bucket/`:

```hcl
# modules/bucket/variables.tf
variable "name" {
  type        = string
  description = "Globally unique bucket name."
}

variable "expire_after_days" {
  type        = number
  default     = 90
  description = "Delete objects this many days after creation."

  validation {
    condition     = var.expire_after_days >= 1
    error_message = "expire_after_days must be at least 1."
  }
}
```

```hcl
# modules/bucket/main.tf
resource "aws_s3_bucket" "this" {
  bucket = var.name
}

resource "aws_s3_bucket_versioning" "this" {
  bucket = aws_s3_bucket.this.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "this" {
  bucket                  = aws_s3_bucket.this.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_lifecycle_configuration" "this" {
  bucket = aws_s3_bucket.this.id

  rule {
    id     = "expire"
    status = "Enabled"

    filter {}

    expiration {
      days = var.expire_after_days
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }
}
```

```hcl
# modules/bucket/outputs.tf
output "arn" {
  value = aws_s3_bucket.this.arn
}

output "name" {
  value = aws_s3_bucket.this.bucket
}
```

The module has no `provider` block: the caller's provider configuration is passed down automatically. That keeps the module reusable in any region and any account.

A root module calls it:

```hcl
module "exports" {
  source            = "./modules/bucket"
  name              = "scheduler-exports-${var.env}-example"
  expire_after_days = var.env == "prod" ? 365 : 30
}

output "exports_bucket_arn" {
  value = module.exports.arn
}
```

The resources now have module-prefixed addresses, such as `module.exports.aws_s3_bucket.this`. Calling the module twice, say `module "exports"` and `module "audit_logs"`, creates two independent sets of four resources each, all with public access blocked and expiry configured, because the module makes that the only way to get a bucket.

That's the real value of a module: **a reviewed baseline**. Every team that asks for a bucket gets versioning, blocked public access and expiry (and encryption, which S3 applies to every new object by default), without having to remember them.

```warn header="Moving resources into a module changes their addresses"
If the bucket already exists as `aws_s3_bucket.exports`, wrapping it in a module changes its address to `module.exports.aws_s3_bucket.this`. To Terraform that looks like "destroy the old one, create a new one". Tell it the resource moved instead, with a `moved` block in the root module:

    moved {
      from = aws_s3_bucket.exports
      to   = module.exports.aws_s3_bucket.this
    }

(one per resource), and confirm the plan shows no destroys before you apply.
```

### Good module design

- **Few, meaningful inputs**, with defaults and validation. A module with fifty variables is a configuration language of its own.
- **Outputs for what callers need** (ids, names, endpoints), nothing more.
- **No hidden assumptions**: network ids, names and tags come in as variables.
- **Small and focused**: "a bucket with our baseline", "a Postgres instance with our baseline", not "the whole platform".
- **Versioned**, which is the next section.

## Versioning modules

`source = "./modules/bucket"` always uses whatever is in the directory now. That's fine inside one repository. Shared modules live in their own repository or a registry, and callers pin a version:

```hcl
module "exports" {
  source = "git::https://github.com/example-org/terraform-modules.git//bucket?ref=v1.4.0"
  name   = "scheduler-exports-${var.env}-example"
}
```

`//bucket` is the subdirectory, `?ref=v1.4.0` a git tag. From a registry, the syntax is `source = "example-org/bucket/aws"` plus `version = "~> 1.4"`.

Without a pinned version, a change to the module changes **every environment** the next time anyone applies anything. With versions, you roll a module change out deliberately: bump `dev` to `v1.5.0`, apply, watch it, then staging, then production.

## Remote state per environment and per component

[The first article](info:terraform) introduced remote state with locking. With several environments and components, the rule is: **separate state for each environment and each component**. Then a mistake in one can only touch that one:

```
s3://example-terraform-state/
├── network/dev/terraform.tfstate
├── network/prod/terraform.tfstate
├── scheduler/dev/terraform.tfstate
└── scheduler/prod/terraform.tfstate
```

Each configuration names its own `key` in its backend block. Production state lives best in a **separate cloud account** (or project, or subscription) from dev, with separate credentials, so that a dev pipeline physically can't touch production.

## Environments: directories or workspaces

Two common layouts.

**A directory per environment**, each a small root module that calls the shared modules with its own inputs and its own backend:

```
infra/
├── modules/
│   ├── bucket/
│   └── network/
└── envs/
    ├── dev/
    │   ├── main.tf        module calls with dev's inputs
    │   └── backend.tf     key = "scheduler/dev/terraform.tfstate"
    └── prod/
        ├── main.tf        module calls with prod's inputs
        └── backend.tf     key = "scheduler/prod/terraform.tfstate"
```

You `cd envs/prod` to work on production, and the path, the state, the credentials and the module versions all say so explicitly. Some duplication between `dev/main.tf` and `prod/main.tf` is the price, and many teams consider it a feature: the difference between environments is visible in a diff. Tools such as Terragrunt exist to reduce that duplication.

**Workspaces** (`terraform workspace new prod`) keep one configuration with several states, and `terraform.workspace` tells the code which one is active. It's compact, but the environment is invisible in the code: the only thing between you and applying a dev change to production is remembering which workspace you selected. Many teams use workspaces for short-lived copies (a test environment per pull request) and directories for long-lived environments.

Whichever layout you pick, keep these principles:

- **Same modules, different inputs.** Staging should differ from production only in size and a few settings, so staging tests what you ship.
- **Promote, don't copy.** A change goes dev → staging → production through the same pipeline, as a module version bump.
- **Protect production**: required approvals, a separate account, and stricter policy checks.

## Sharing values between stacks

The network stack creates subnets; the scheduler stack needs their ids. Don't copy ids by hand. The network stack exports them as outputs, and the scheduler stack reads them, preferably through a **data source** that looks the resources up:

```hcl
data "aws_vpc" "main" {
  tags = { Name = "scheduler-${var.env}" }
}

data "aws_subnets" "app" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.main.id]
  }

  tags = { tier = "app" }
}
```

(This assumes the network stack tags its VPC and subnets that way.) The alternative, the `terraform_remote_state` data source, reads another stack's outputs straight from its state file, which means the reader needs access to that whole state, secrets included. Data sources or a parameter store keep the coupling narrower.

Order applies by dependency: network first, then databases and clusters, then applications, and avoid cycles between stacks.

## Testing and policy

- **`terraform fmt -check` and `terraform validate`** on every pull request: cheap, and they catch syntax and type errors.
- **`terraform test`** runs assertions against a module. With a mocked provider, it runs without cloud credentials and without creating anything:

  ```hcl
  # modules/bucket/tests/bucket.tftest.hcl
  mock_provider "aws" {}

  variables {
    name = "scheduler-exports-test-example"
  }

  run "blocks_public_access" {
    command = plan

    assert {
      condition     = aws_s3_bucket_public_access_block.this.block_public_policy == true
      error_message = "The bucket must block public policies."
    }
  }

  run "rejects_zero_expiry" {
    command = plan

    variables {
      expire_after_days = 0
    }

    expect_failures = [var.expire_after_days]
  }
  ```

  Run it from `modules/bucket` with `terraform init`, then `terraform test`. No credentials are needed, and the output ends with `Success! 2 passed, 0 failed.` The second run checks that the validation rule actually rejects bad input. Tests that apply real resources in a sandbox account and destroy them afterwards catch more (permissions, quotas, provider quirks), at the cost of time and money.
- **Policy as code**: scanners like `trivy config` and `checkov`, or policies in Open Policy Agent, check configurations and plans for public buckets, unencrypted storage, `0.0.0.0/0` rules and missing tags.
- **Cost estimates** on the plan, as [Managed services and cost](info:managed-services-cost) describes.
- **Drift detection**: a scheduled `plan` per stack.

## What goes wrong

- **Giant modules** with dozens of inputs that nobody understands.
- **Unpinned module sources**, so a module change silently lands in every environment.
- **One state for everything**, or state shared between environments.
- **The wrong workspace selected** at the wrong moment.
- **Reviewers reading the code diff but not the plan.**
- **Staging and production drifting apart** until staging no longer tests anything.

## Summary

- A module is a directory with inputs (variables) and outputs; use it to give every team a reviewed baseline.
- Use `moved` blocks when refactoring into modules, so Terraform doesn't destroy and recreate.
- Pin shared modules to a version and promote version bumps from dev to production.
- Keep separate state, and ideally separate accounts and credentials, per environment and per component.
- Directories per environment make the environment explicit; workspaces suit short-lived copies.
- Share values with outputs and data sources; test modules with `terraform test`, policy scanners and plans in CI.

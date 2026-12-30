# Infrastructure as code with Terraform

Someone creates the production database by clicking through the cloud console. A year later, nobody knows which settings were chosen or why, and building a second copy for staging means guessing. **Infrastructure as code** (IaC) treats servers, networks, databases, and permissions the way you already treat application code: describe them in files, review changes in pull requests, and let a tool make reality match the files.

It replaces "someone clicked around in the cloud console and nobody remembers what" with a history you can read, review and roll back. This chapter uses **Terraform**, the most widely used IaC tool, and AWS as the example cloud. The ideas carry over to Google Cloud and Azure, and the last section maps the names.

```smart header="What was run for this chapter"
Terraform needs a cloud account to plan or apply anything, and none was used to write this chapter. The configurations are minimal and follow the providers' documented resources, but they weren't applied. Where the article says what `plan` or `apply` prints, it describes the shape of the output rather than quoting a real run. Run them in a sandbox account and read every plan.

Some commands need no account at all. With Terraform 1.17 and AWS provider 6.75, `terraform init`, `terraform validate` and `terraform fmt -check` pass on this article's `main.tf`, and the module test in [the next article](info:terraform-modules) passes too.
```

## How Terraform works

- You write **configuration** in HCL, Terraform's language, in `.tf` files: the **resources** you want, plus **variables**, **outputs** and **data sources**.
- **Providers** are plugins that talk to an API: AWS, Google Cloud, Azure, Kubernetes, Cloudflare, GitHub, and hundreds more. `terraform init` downloads them.
- `terraform plan` compares your configuration with the **state** (Terraform's record of what it created) and with reality, and shows the **changes** it would make.
- `terraform apply` makes those changes.
- The **state** maps each resource in your files to a real object, such as a bucket name or an instance id. It's Terraform's memory.

Terraform is **declarative**: you describe the end state, and Terraform works out the steps. You never write "create a bucket"; you write "there is a bucket", and Terraform creates it, changes it, or leaves it alone.

```smart header="OpenTofu"
In 2023 HashiCorp changed Terraform's license from an open-source one to a source-available one, and the community forked the last open version as **OpenTofu**. The command is `tofu` instead of `terraform`; the language, the workflow and most providers are shared. Everything in this chapter applies to both. Check which one your team uses.
```

## A first configuration

Our scheduler from [the project chapter](info:load-test) exports finished-job reports to object storage. Here's the bucket, in `main.tf`:

```hcl
terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  type    = string
  default = "eu-west-1"
}

variable "env" {
  type = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.env)
    error_message = "env must be dev, staging or prod."
  }
}

resource "aws_s3_bucket" "exports" {
  bucket = "scheduler-exports-${var.env}-example"
}

resource "aws_s3_bucket_versioning" "exports" {
  bucket = aws_s3_bucket.exports.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_public_access_block" "exports" {
  bucket                  = aws_s3_bucket.exports.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "exports_bucket_arn" {
  value = aws_s3_bucket.exports.arn
}
```

Read it top to bottom:

- `required_providers` **pins** the provider. `~> 6.0` allows any 6.x release, but not 7.0, which may contain breaking changes. `terraform init` records the exact version it picked in `.terraform.lock.hcl`; commit that file, so every machine and every CI run uses the same provider version.
- `provider "aws"` configures the provider. There are no credentials in the file: the provider reads them from the environment (`AWS_PROFILE`, or short-lived credentials from single sign-on or CI). Never put keys in `.tf` files.
- A **variable** with a `validation` block rejects typos before anything happens: `-var env=prd` fails at plan time.
- Each `resource` block has a **type** (`aws_s3_bucket`) and a **local name** (`exports`). Together they form an **address**, `aws_s3_bucket.exports`, which is how Terraform tracks it.
- `aws_s3_bucket.exports.id` is a **reference** to another resource's attribute. References also tell Terraform the order: the versioning and public-access settings can only be created after the bucket exists. You rarely need to state dependencies yourself.
- Bucket names are global across all AWS accounts, so a real one needs a unique suffix.

Install Terraform ([developer.hashicorp.com/terraform/install](https://developer.hashicorp.com/terraform/install), or `brew install hashicorp/tap/terraform` on a Mac), then run it in the folder that holds `main.tf`:

```bash
terraform init
terraform plan -var env=dev
terraform apply -var env=dev
```

Without an AWS account, stop after `init` and run `terraform validate` instead: it checks the configuration (syntax, types, references) and prints `Success! The configuration is valid.` A `plan` without credentials fails with `No valid credential sources found`.

With an account, `plan` lists the three resources with a `+` (create) and ends with a summary line saying 3 to add, 0 to change, 0 to destroy. `apply` shows the same plan, asks you to type `yes`, creates them, and prints the output `exports_bucket_arn`.

## Always read the plan

The plan tells you what will happen **before** it happens. Every resource in it is marked with a symbol:

| Symbol | Meaning |
|---|---|
| `+` | create |
| `~` | update in place |
| `-` | destroy |
| `-/+` | destroy, then create a replacement |

Now suppose someone changes `env` from `dev` to `prod` on an existing stack. The bucket's name depends on `env`, and a bucket can't be renamed, so the plan marks `aws_s3_bucket.exports` with `-/+`, explains that the `bucket` attribute **forces replacement**, and the summary counts it under both "add" and "destroy". For an empty bucket that's harmless. With a database, **"forces replacement" means deleting the database**. Learning to spot `-/+` and `destroy` in a plan is the most important Terraform safety habit, which is why teams run `plan` in CI on every pull request, post it for reviewers, and require approval before `apply`.

For resources that must never be destroyed by accident, add a guard:

```hcl
resource "aws_s3_bucket" "exports" {
  bucket = "scheduler-exports-${var.env}-example"

  lifecycle {
    prevent_destroy = true
  }
}
```

Now any plan that would destroy the bucket fails with an error instead of proceeding. Other `lifecycle` settings: `create_before_destroy` (build the replacement first, for things that must stay available) and `ignore_changes` (tolerate attributes that something else manages, such as an autoscaler's instance count).

## Drift

Reality can change behind Terraform's back: someone edits a setting in the console, or another tool modifies a resource. The next `plan` refreshes its view of the real objects, notices the difference, and proposes changes to put things back, with a note that objects changed outside of Terraform. That's **drift detection**.

Teams run a scheduled `plan` to catch drift and decide each time whether to revert reality or update the code. The rule to aim for: **the code is the source of truth, and the console is read-only**.

## The state file is sensitive

After `apply`, Terraform writes `terraform.tfstate`: a JSON file with every resource it manages and **all of their attributes**, including sensitive ones. A database password generated by Terraform, a private key, a connection string: all stored in it in **plain text**. Marking a value `sensitive = true` only hides it from the terminal output; the state still contains it.

Consequences:

- **Never commit state to git.** Add `*.tfstate*` and `.terraform/` to `.gitignore`.
- **Store state remotely**, encrypted, with access control and versioning, so it can't be lost with a laptop and a bad apply can be undone.
- **Lock the state**, so two people or pipelines can't apply at the same time and corrupt it.
- **Treat access to state as access to the secrets in it.**
- **Prefer not to have secrets in state at all.** For example, AWS's managed Postgres can generate and rotate the master password itself and keep it in its secrets service (`manage_master_user_password = true` on `aws_db_instance`), so Terraform never sees it. [Secrets management](info:secrets-management) covers the rest.

A remote backend on S3 looks like this:

```hcl
terraform {
  backend "s3" {
    bucket       = "example-terraform-state"
    key          = "scheduler/dev/terraform.tfstate"
    region       = "eu-west-1"
    encrypt      = true
    use_lockfile = true
  }
}
```

`use_lockfile` makes Terraform write a lock object next to the state while it works, using S3's conditional writes (Terraform 1.11 and later; older configurations used a separate DynamoDB table for the lock, which is now deprecated). The state bucket itself is created once, by hand or by a separate small configuration, with versioning on. Google Cloud (`gcs`) and Azure (`azurerm`) backends lock natively.

## Importing what already exists

Most companies have resources that were created by hand before anyone used Terraform. An `import` block brings one under management without recreating it:

```hcl
import {
  to = aws_s3_bucket.exports
  id = "scheduler-exports-dev-example"
}
```

The next `plan` shows the bucket being imported, plus any differences between the real bucket and your configuration. Adjust the configuration until the plan shows no changes, apply, and from then on changes go through code.

## Workflow habits

1. Configuration lives in git; changes go through pull requests.
2. CI runs `terraform fmt -check`, `terraform validate` and `terraform plan`, and posts the plan on the pull request. A scanner such as `trivy config` or `checkov` flags public buckets, open firewall rules and unencrypted volumes.
3. A human reads the plan, looking for destroys and replacements.
4. `apply` runs from CI with short-lived credentials, not from laptops.
5. Providers are pinned, and the lockfile is committed.
6. Infrastructure is split into small, separate configurations (network, database, app), so one mistake has a small blast radius. [Terraform modules and environments](info:terraform-modules) goes further, if you want it.

## Other clouds

The same configuration on another cloud uses that cloud's provider and resource types, with the same workflow:

| Concept | AWS | Google Cloud | Azure |
|---|---|---|---|
| Provider | `hashicorp/aws` | `hashicorp/google` | `hashicorp/azurerm` |
| Object storage | `aws_s3_bucket` | `google_storage_bucket` | `azurerm_storage_account` + `azurerm_storage_container` |
| Remote state backend | `s3` | `gcs` | `azurerm` |

Each cloud also has its own native tool (CloudFormation and the CDK on AWS, Bicep on Azure; Google's Infrastructure Manager runs Terraform itself), and there are general-purpose alternatives that use real programming languages, such as Pulumi. Terraform's appeal is one workflow across all of them.

## Summary

- Infrastructure as code: describe infrastructure in reviewed files, and let a tool make reality match.
- `init` downloads providers, `plan` shows the changes, `apply` makes them; the state records what Terraform manages.
- Read every plan for `destroy` and `-/+` (forces replacement); guard critical resources with `prevent_destroy`.
- Drift is reality changing behind Terraform's back; scheduled plans catch it.
- State contains secrets in plain text: keep it out of git, in an encrypted, versioned, locked remote backend.
- Pin providers, commit the lockfile, run plans in CI, apply from CI.

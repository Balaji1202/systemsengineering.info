importance: 4

---

# Refactor without destroying

A running stack has these resources, created by the configuration in [the first article](info:terraform):

```
aws_s3_bucket.exports
aws_s3_bucket_versioning.exports
aws_s3_bucket_public_access_block.exports
```

You replace them with `module "exports"` calling `modules/bucket`. Write everything the root module needs so that `terraform plan` shows **no destroys**, and say what the plan *will* still show and why.

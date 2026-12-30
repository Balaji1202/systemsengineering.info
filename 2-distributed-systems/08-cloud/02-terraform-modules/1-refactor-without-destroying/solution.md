The module call, plus one `moved` block per existing resource:

```hcl
module "exports" {
  source = "./modules/bucket"
  name   = "scheduler-exports-${var.env}-example"
}

moved {
  from = aws_s3_bucket.exports
  to   = module.exports.aws_s3_bucket.this
}

moved {
  from = aws_s3_bucket_versioning.exports
  to   = module.exports.aws_s3_bucket_versioning.this
}

moved {
  from = aws_s3_bucket_public_access_block.exports
  to   = module.exports.aws_s3_bucket_public_access_block.this
}
```

The bucket name must stay exactly the same: a different `name` would force replacement even with the `moved` block.

The plan then reports the three resources as moved (no changes to the real objects), and **one resource to add**: `module.exports.aws_s3_bucket_lifecycle_configuration.this`, because the module's baseline includes an expiry rule the old configuration didn't have. That's a real behavior change (objects older than 90 days will be deleted), so it deserves its own review; set `expire_after_days` deliberately before applying.

After the change has been applied everywhere, the `moved` blocks can stay as documentation or be removed in a later release.

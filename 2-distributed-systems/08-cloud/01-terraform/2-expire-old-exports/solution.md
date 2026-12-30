```hcl
resource "aws_s3_bucket_lifecycle_configuration" "exports" {
  bucket = aws_s3_bucket.exports.id

  rule {
    id     = "expire-old-exports"
    status = "Enabled"

    filter {}

    expiration {
      days = 90
    }

    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }
}
```

The empty `filter {}` applies the rule to every object in the bucket; a `prefix` inside it would limit the rule to, say, `reports/`. The plan shows one resource to add and nothing else, which is what a pure addition should look like.

This is also a cost decision, which [Managed services and cost](info:managed-services-cost) returns to: storage you never delete is storage you pay for every month.

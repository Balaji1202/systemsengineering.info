importance: 4

---

# Expire old exports

The exports bucket keeps everything forever, and with versioning on, it also keeps every overwritten or deleted version. Add a resource to the configuration that:

- deletes export files 90 days after they were created;
- deletes non-current versions 30 days after they stopped being current.

Use the AWS provider's lifecycle configuration resource for S3, and run `terraform fmt` and `terraform validate` if you have Terraform installed.

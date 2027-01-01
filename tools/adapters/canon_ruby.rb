#!/usr/bin/env ruby
# frozen_string_literal: true

# Reference adapter for the moxml conformance runner, wrapping the Ruby
# canon gem (moxml/canon). Speaks moxml-conformance-adapter/1 over
# newline-delimited JSON-RPC 2.0 on stdin/stdout.
#
# Usage:
#   ruby tools/adapters/canon_ruby.rb
#
# The adapter reports the canon gem version it loaded; install the gem first
# (`gem install canon --no-document`).

require "json"
require "digest"
require "stringio"

begin
  require "canon"
rescue LoadError
  warn "canon gem is not installed (gem install canon --no-document)"
  exit 1
end

module ConformanceCanonAdapter
  PROTOCOL = "moxml-conformance-adapter/1"

  # canonical limit_type -> corpus limit code (moxml/conformance#5 vocabulary).
  LIMIT_CODES = {
    file_size: "CANON_MAX_FILE_SIZE",
    node_count: "CANON_MAX_NODE_COUNT",
    document_depth: "CANON_MAX_DEPTH",
    entity_expansion: "CANON_MAX_ENTITY_EXPANSION",
    diff_lines: "CANON_MAX_DIFF_LINES",
    cbor_depth: "CANON_MAX_CBOR_DEPTH",
    cbor_nodes: "CANON_MAX_CBOR_NODES",
    toml_depth: "CANON_MAX_TOML_DEPTH",
    toml_nodes: "CANON_MAX_TOML_NODES",
    rdfc_quads: "CANON_MAX_RDFC_QUADS",
    rdfc_depth: "CANON_MAX_RDFC_DEPTH",
    jsonld_depth: "CANON_MAX_JSONLD_DEPTH",
    jsonld_nodes: "CANON_MAX_JSONLD_NODES",
    jsonld_quads: "CANON_MAX_JSONLD_QUADS",
    jsonld_context_depth: "CANON_MAX_JSONLD_CONTEXT_DEPTH",
    multidoc_documents: "CANON_MAX_MULTIDOC_DOCUMENTS",
    jsonl_lines: "CANON_MAX_JSONL_LINES",
    jsonl_record_bytes: "CANON_MAX_JSONL_RECORD_BYTES",
    package_part_count: "CANON_MAX_PACKAGE_PART_COUNT",
    package_uncompressed_size: "CANON_MAX_PACKAGE_UNCOMPRESSED_SIZE",
    package_compression_ratio: "CANON_MAX_PACKAGE_COMPRESSION_RATIO",
  }.freeze

  # Hazard classes this adapter enforces and reports as structured limit
  # errors (moxml/conformance#5). Stream-buffer caps (hazard/stream-buffer)
  # are not declared: canon's streaming lanes have no max_buffer_bytes knob
  # yet (tracked blocker in the corpus README).
  HAZARD_CLASSES = %w[
    entity-expansion external-entities depth size node-count duplicate-keys
    non-finite integer-range utf8 yaml-alias multidoc cbor rdfc-poison
    rdfc-depth rdfc-work-budget package-zip-bomb package-unsafe-entry
    jsonld-depth
  ].freeze

  OPERATIONS = %w[
    canonicalize digest preimage verify diff merge patch parse serialize validate
  ].freeze

  FORMATS = %w[
    json xml html yaml toml cbor nquads jsonld jws jwk cose c2pa a2a scitt
    package
  ].freeze

  SPECS = %w[
    rfc8785 oster-ts-1000 c14n-1.0 c14n-1.1 exc-c14n c14n-subset
    canon-c14n-w1.1 rdfc-1.0 rfc8949 jsonld-1.1 rfc7515 rfc7638 rfc9052
    c2pa-2.2 a2a-1.0 scitt data-integrity toml-1.1
    canon-json-formatter canon-yaml-canonical canon-html-canonical
    canon-equivalence rfc6902 rfc7396 rfc5261
  ].freeze

  # Digest lane features. lane/streaming gates the streaming-digest vectors
  # (Canon::Digest.digest_io over the canonical form; the JCS lane hashes
  # the RFC 8785 canonical bytes).
  LANE_FEATURES = %w[lane/streaming].freeze

  # Ruby Canon comparison-result integer constants -> canonical snake_case
  # difference codes (the same names canon-rs emits).
  DIFF_CODE_NAMES = {
    Canon::Comparison::MISSING_ATTRIBUTE => "missing_attribute",
    Canon::Comparison::MISSING_NODE => "missing_node",
    Canon::Comparison::UNEQUAL_ATTRIBUTES => "unequal_attributes",
    Canon::Comparison::UNEQUAL_COMMENTS => "unequal_comments",
    Canon::Comparison::UNEQUAL_DOCUMENTS => "unequal_documents",
    Canon::Comparison::UNEQUAL_ELEMENTS => "unequal_elements",
    Canon::Comparison::UNEQUAL_NODES_TYPES => "unequal_node_types",
    Canon::Comparison::UNEQUAL_TEXT_CONTENTS => "unequal_text_contents",
    Canon::Comparison::MISSING_HASH_KEY => "missing_hash_key",
    Canon::Comparison::UNEQUAL_HASH_VALUES => "unequal_hash_values",
    Canon::Comparison::UNEQUAL_HASH_KEY_ORDER => "unequal_hash_key_order",
    Canon::Comparison::UNEQUAL_ARRAY_LENGTHS => "unequal_array_lengths",
    Canon::Comparison::UNEQUAL_ARRAY_ELEMENTS => "unequal_array_elements",
    Canon::Comparison::UNEQUAL_TYPES => "unequal_types",
    Canon::Comparison::UNEQUAL_PRIMITIVES => "unequal_primitives",
  }.freeze

  # Node-set selection features. canon supports XPath subset selection for
  # C14N subset and Exclusive C14N (moxml/conformance xml-c14n family).
  # profile/spec-bytes is deliberately NOT declared: canon's default XML
  # canonical form is the W1.1 comparison-and-digest form (blank-run
  # normalization, DTD ATTLIST defaults off by default), not W3C C14N 1.1
  # specification bytes.
  SELECTION_FEATURES = %w[selection/xpath-subset].freeze

  # Capabilities this adapter declares. Only operations/formats the adapter
  # actually implements are listed: the runner skips cases whose required
  # capability is absent. format/toml depends on the optional teptris gem
  # (Canon::Toml.available?), so a Ruby install without teptris reports the
  # TOML cases as capability skips instead of false failures.
  CAPABILITIES = (
    OPERATIONS.map { |op| "operation/#{op}" } +
    FORMATS.reject { |format| format == "toml" && !Canon::Toml.available? }
           .map { |format| "format/#{format}" } +
    SPECS.map { |spec| "spec/#{spec}" } +
    SELECTION_FEATURES +
    LANE_FEATURES +
    HAZARD_CLASSES.map { |klass| "hazard/#{klass}" }
  ).freeze

  module_function

  # Digest of the installed canon gem artifact: SHA-256 over the sorted
  # gemspec file list with each file's own SHA-256. Binds compatibility
  # claims and conformance reports to the exact gem contents.
  def implementation_digest
    @implementation_digest ||= begin
      spec = Gem.loaded_specs["canon"]
      sha = Digest::SHA256.new
      if spec
        spec.files.sort.each do |file|
          path = File.join(spec.full_gem_path, file)
          next unless File.file?(path)

          sha << file << "\0" << Digest::SHA256.file(path).hexdigest << "\n"
        end
        "sha256:#{sha.hexdigest}"
      else
        "sha256:#{Digest::SHA256.hexdigest("canon-#{Canon::VERSION}")}"
      end
    end
  end

  # base64 via pack/unpack: the base64 gem is no longer a default gem in
  # Ruby 3.4, and the adapter must run with only the canon gem installed.
  def b64_encode(bytes)
    [bytes].pack("m0")
  end

  def b64_decode(text)
    text.unpack1("m0")
  end

  # Error messages can carry the offending raw byte (a duplicate key such
  # as "\xC3\xA9" in invalid UTF-8 input); JSON.generate refuses invalid
  # UTF-8, so every string in a response is scrubbed to valid UTF-8 first.
  def scrub(value)
    case value
    when String
      value.dup.force_encoding(Encoding::UTF_8).scrub("?")
    when Hash
      value.transform_values { |item| scrub(item) }
    when Array
      value.map { |item| scrub(item) }
    else
      value
    end
  end

  def respond(id, result)
    payload = { "jsonrpc" => "2.0", "id" => id, "result" => scrub(result) }
    $stdout.write(JSON.generate(payload))
    $stdout.write("\n")
    $stdout.flush
  end

  def respond_error(id, code, message)
    payload = {
      "jsonrpc" => "2.0", "id" => id,
      "error" => { "code" => code, "message" => scrub(message) }
    }
    $stdout.write(JSON.generate(payload))
    $stdout.write("\n")
    $stdout.flush
  end

  def utf8(bytes)
    bytes.dup.force_encoding(Encoding::UTF_8)
  end

  def jcs_refusal_code(message)
    case message
    when /duplicate key/ then "duplicate_key"
    when /surrogate/ then "lone_surrogate"
    when /finite/ then "non_finite"
    when /IEEE 754 double range|exact integer|integer/ then "integer_out_of_range"
    when /UTF-8|Unicode|encoding/ then "invalid_utf8"
    when /strict JSON|unexpected|syntax/ then "malformed_json"
    else "malformed_json"
    end
  end

  def cbor_error_code(error)
    case error
    when Canon::CborDuplicateKeyError then "duplicate_key"
    when Canon::CborParseError
      error.message =~ /UTF-8|utf8|invalid/i ? "invalid_utf8" : "malformed_cbor"
    when Canon::CborEncodeError then "malformed_cbor"
    else "malformed_cbor"
    end
  end

  def error_payload(error)
    case error
    when Canon::SizeLimitExceededError
      code = LIMIT_CODES[error.limit_type] ||
             "CANON_LIMIT_#{error.limit_type.to_s.upcase}"
      return {
        "status" => "error",
        "error" => {
          "code" => code,
          "limit_type" => error.limit_type.to_s,
          "message" => error.message,
        },
      }
    when Canon::AgentPayload::Error
      return {
        "status" => "error",
        "error" => {
          "code" => error.reason.to_s,
          "message" => error.message,
        },
      }
    when Canon::Json::JCS::Error
      return {
        "status" => "error",
        "error" => {
          "code" => jcs_refusal_code(error.message),
          "message" => error.message,
        },
      }
    when Canon::CborDuplicateKeyError, Canon::CborParseError,
         Canon::CborEncodeError, Canon::CborNotDeterministicError
      return {
        "status" => "error",
        "error" => {
          "code" => cbor_error_code(error),
          "message" => error.message,
        },
      }
    when Canon::RdfcError
      return {
        "status" => "error",
        "error" => {
          "code" => "CANON_MAX_RDFC_ITERATIONS",
          "limit_type" => "rdfc_work_budget",
          "message" => error.message,
        },
      }
    when Canon::Package::UnsafeEntryError
      code = error.message.start_with?("duplicate entry name") ? "duplicate_entry" : "unsafe_entry"
      return {
        "status" => "error",
        "error" => { "code" => code, "message" => error.message },
      }
    when Canon::NQuadsParseError
      return {
        "status" => "error",
        "error" => { "code" => "malformed_nquads", "message" => error.message },
      }
    when Moxml::ParseError
      code = error.message =~ /encoding|UTF-8|invalid bytes/i ? "invalid_utf8" : "malformed_xml"
      return {
        "status" => "error",
        "error" => { "code" => code, "message" => error.message },
      }
    when ArgumentError
      if error.message =~ /invalid byte sequence|invalid encoding/i
        return {
          "status" => "error",
          "error" => { "code" => "invalid_utf8", "message" => error.message },
        }
      end
      if error.message =~ /XPath|predicate|xpath/i
        return {
          "status" => "error",
          "error" => { "code" => "invalid_xpath", "message" => error.message },
        }
      end
    when Canon::TomlUnavailableError
      return {
        "status" => "error",
        "error" => { "code" => "engine_unavailable", "message" => error.message },
      }
    when Canon::TomlParseError
      code = error.message =~ /duplicate key/ ? "duplicate_key" : "malformed_toml"
      return {
        "status" => "error",
        "error" => { "code" => code, "message" => error.message },
      }
    when Canon::JsonLdError, Canon::JsonLdRemoteContextError
      return {
        "status" => "error",
        "error" => { "code" => "jsonld_error", "message" => error.message },
      }
    when Canon::TomlError
      return {
        "status" => "error",
        "error" => { "code" => "malformed_toml", "message" => error.message },
      }
    when Canon::PatchUnrepresentableError
      return {
        "status" => "error",
        "error" => { "code" => "unrepresentable", "message" => error.message },
      }
    when Canon::PatchError
      return {
        "status" => "error",
        "error" => { "code" => "patch_error", "message" => error.message },
      }
    when Canon::ValidationError
      return {
        "status" => "error",
        "error" => {
          "code" => error.message =~ /YAML/i ? "malformed_yaml" : "validation_error",
          "message" => error.message,
        },
      }
    when Canon::Error
      if error.message =~ /Relative namespace URI/i
        return {
          "status" => "error",
          "error" => { "code" => "invalid_namespace_uri", "message" => error.message },
        }
      end
    end
    {
      "status" => "error",
      "error" => {
        "code" => "implementation_error",
        "message" => "#{error.class}: #{error.message}",
      },
    }
  end

  def ok_output(bytes, media_type = nil)
    result = { "status" => "ok", "output_b64" => b64_encode(bytes) }
    result["media_type"] = media_type if media_type
    result
  end

  # --- JSON-LD options ------------------------------------------------------

  def jsonld_kwargs(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    kwargs = {}
    kwargs[:base] = options["base"] if options["base"]
    if options["rdfDirection"] == "i18n-datatype"
      kwargs[:rdf_direction] = :i18n_datatype
    elsif options["rdfDirection"] == "compound-literal"
      kwargs[:rdf_direction] = :compound_literal
    end
    contexts = {}
    inputs.each do |name, input|
      next unless name.start_with?("context:")

      contexts[name.delete_prefix("context:")] = utf8(b64_decode(input["data_b64"]))
    end
    kwargs[:contexts] = contexts unless contexts.empty?
    if inputs["expand_context"]
      kwargs[:expand_context] = utf8(b64_decode(inputs["expand_context"]["data_b64"]))
    end
    kwargs
  end

  # --- canonicalize ---------------------------------------------------------

  def canonicalize(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    input = b64_decode(inputs.fetch("input")["data_b64"])
    format = options["format"]
    case format
    when "json"
      case options["lane"]
      when "jcs"
        if options["input_kind"] == "ieee754-double-bits"
          value = input.unpack1("G")
          return ok_output(Canon::Json::JCS.serialize(value).b, "application/json")
        end
        return ok_output(Canon::AgentPayload.jcs_preimage(input).b, "application/json")
      when "formatter"
        return ok_output(Canon.format_json(utf8(input)).b, "application/json")
      else
        return ok_output(Canon::Json::JCS.canonicalize(input).b, "application/json")
      end
    when "xml"
      with_comments = options["with_comments"] ? true : false
      case options["mode"]
      when "exclusive"
        prefixes = options["inclusive_ns_prefixes"] || []
        begin
          output = Canon::Xml::ExclusiveC14n.canonicalize(
            utf8(input), with_comments: with_comments,
                         inclusive_ns_prefixes: prefixes,
                         xpath: options["xpath"]
          )
        rescue ArgumentError => e
          code = e.message =~ /invalid byte sequence|invalid encoding/i ? "invalid_utf8" : "invalid_xpath"
          return { "status" => "error", "error" => { "code" => code, "message" => e.message } }
        end
        return ok_output(output.b, "application/xml")
      when "subset"
        begin
          output = Canon::Xml::C14n.canonicalize_subset(
            utf8(input), options.fetch("xpath"), with_comments: with_comments
          )
        rescue ArgumentError => e
          code = e.message =~ /invalid byte sequence|invalid encoding/i ? "invalid_utf8" : "invalid_xpath"
          return { "status" => "error", "error" => { "code" => code, "message" => e.message } }
        end
        return ok_output(output.b, "application/xml")
      else
        output = Canon::Xml::C14n.canonicalize(
          utf8(input), with_comments: with_comments
        )
        return ok_output(output.b, "application/xml")
      end
    when "cbor"
      return ok_output(Canon::Cbor.canonical_form(input), "application/cbor")
    when "nquads"
      if options["output"] == "identifiers-map"
        identifiers = Canon::Rdfc.canonicalize_with_identifiers(utf8(input))
                           .issued_identifiers
        return ok_output(JSON.generate(identifiers).b, "application/json")
      end
      return ok_output(Canon::Rdfc.canonicalize(utf8(input)).b, "application/n-quads")
    when "jsonld"
      kwargs = jsonld_kwargs(case_params)
      begin
        return ok_output(
          Canon::Jsonld.canonical_rdf(utf8(input), **kwargs).b, "application/n-quads"
        )
      rescue Canon::SizeLimitExceededError
        raise
      rescue Canon::Error => e
        return {
          "status" => "error",
          "error" => { "code" => "jsonld_error", "message" => e.message },
        }
      end
    when "html"
      return ok_output(Canon.format_html(utf8(input)).b, "text/html")
    when "yaml"
      if options["lane"] == "multidoc"
        return ok_output(
          Canon.yaml_multidoc_canonical_form(utf8(input)).b, "application/yaml"
        )
      end
      return ok_output(Canon.format_yaml(utf8(input)).b, "application/yaml")
    when "toml"
      return ok_output(Canon.toml_canonical_form(utf8(input)).b, "application/toml")
    end
    { "status" => "unsupported", "reason" => "canonicalize format #{format.inspect}" }
  end

  # --- digest ---------------------------------------------------------------

  def digest(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    input = b64_decode(inputs.fetch("input")["data_b64"])
    case options["kind"]
    when "jwk_thumbprint"
      jwk = JSON.parse(utf8(input))
      return ok_output(Canon::AgentPayload.jwk_thumbprint(jwk).b, "text/plain")
    when "jcs_digest"
      return ok_output(Canon::AgentPayload.digest(input).b, "text/plain")
    end
    if options["streaming"]
      if options["format"] == "json" && options["lane"] == "jcs"
        canonical = Canon::AgentPayload.jcs_preimage(input)
        return ok_output(Digest::SHA256.hexdigest(canonical).b, "text/plain")
      end
      digest = Canon::Digest.digest_io(
        StringIO.new(input), options.fetch("format").to_sym
      )
      return ok_output(digest.b, "text/plain")
    end
    case options["format"]
    when "json"
      if options["lane"] == "jcs"
        canonical = Canon::AgentPayload.jcs_preimage(input)
        return ok_output(Digest::SHA256.hexdigest(canonical).b, "text/plain")
      end
      return ok_output(Canon.digest_json(utf8(input)).b, "text/plain")
    when "xml"
      return ok_output(Canon.digest_xml(utf8(input)).b, "text/plain")
    when "cbor"
      return ok_output(Canon::Cbor.canonical_digest(input).b, "text/plain")
    when "nquads"
      return ok_output(Canon::Rdfc.canonical_digest(utf8(input)).b, "text/plain")
    when "jsonld"
      kwargs = jsonld_kwargs(case_params)
      return ok_output(
        Canon::Jsonld.canonical_digest(utf8(input), **kwargs).b, "text/plain"
      )
    when "html"
      return ok_output(Canon.digest_html(utf8(input)).b, "text/plain")
    when "yaml"
      return ok_output(Canon.digest_yaml(utf8(input)).b, "text/plain")
    when "toml"
      return ok_output(Canon.toml_canonical_digest(utf8(input)).b, "text/plain")
    end
    { "status" => "unsupported", "reason" => "digest format #{options['format'].inspect}" }
  end

  # --- preimage -------------------------------------------------------------

  def preimage(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    case options["kind"]
    when "jcs"
      input = b64_decode(inputs.fetch("input")["data_b64"])
      return ok_output(Canon::AgentPayload.jcs_preimage(input).b, "application/json")
    when "jwk_thumbprint_preimage"
      jwk = JSON.parse(utf8(b64_decode(inputs.fetch("input")["data_b64"])))
      return ok_output(
        Canon::AgentPayload.jwk_thumbprint_preimage(jwk).b, "application/json"
      )
    when "jws_signing_input"
      header = JSON.parse(utf8(b64_decode(inputs.fetch("header")["data_b64"])))
      payload_bytes = b64_decode(inputs.fetch("payload")["data_b64"])
      payload = if options["payload_kind"] == "raw"
                  payload_bytes
                else
                  Canon::AgentPayload.jcs_preimage(payload_bytes)
                end
      return ok_output(
        Canon::AgentPayload.jws_signing_input(header, payload).b, "text/plain"
      )
    when "cbor"
      input = b64_decode(inputs.fetch("input")["data_b64"])
      return ok_output(Canon::AgentPayload.cbor_canonical_form(input), "application/cbor")
    end
    { "status" => "unsupported", "reason" => "preimage kind #{options['kind'].inspect}" }
  end

  # --- parse ----------------------------------------------------------------

  def parse(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    input = b64_decode(inputs.fetch("input")["data_b64"])
    case options["format"]
    when "html"
      Canon.parse_html(utf8(input))
      return ok_output("".b, "text/plain")
    when "xml"
      Canon.parse_xml(utf8(input))
      return ok_output("".b, "application/xml")
    when "package"
      Canon::Package.open(input)
      return ok_output("".b, "application/octet-stream")
    end
    { "status" => "unsupported", "reason" => "parse format #{options['format'].inspect}" }
  end

  # --- verify ---------------------------------------------------------------

  # Equivalence profiles: inputs `a` and `b`, option `format` and the
  # `profiles` list; the output is a JSON object mapping every profile name
  # to its boolean result (canon Canon::Comparison.equivalent? under each
  # named profile; `default` passes no profile).
  def verify(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    format = options.fetch("format").to_sym
    first = utf8(b64_decode(inputs.fetch("a")["data_b64"]))
    second = utf8(b64_decode(inputs.fetch("b")["data_b64"]))
    result = options.fetch("profiles").each_with_object({}) do |name, out|
      opts = { format: format }
      opts[:profile] = name.to_sym unless name == "default"
      out[name] = Canon::Comparison.equivalent?(first, second, opts) ? true : false
    end
    ok_output(JSON.generate(result).b, "application/json")
  end

  # --- diff -----------------------------------------------------------------

  def tree_node_payload(node)
    {
      "label" => node.label,
      "value" => node.value,
      "attributes" => node.attributes || {},
      "path" => node.xpath,
    }
  end

  def operation_payload(operation)
    payload = { "type" => operation.type.to_s }
    operation.metadata.each do |key, value|
      next if value.nil?

      payload[key.to_s] = if value.is_a?(Canon::TreeDiff::Core::TreeNode)
                            tree_node_payload(value)
                          else
                            value
                          end
    end
    payload
  end

  def semantic_difference_payload(difference)
    {
      "path" => difference.path,
      "dimension" => difference.dimension&.to_s,
      "reason" => difference.reason,
      "normative" => difference.normative ? true : false,
      "serialized_before" => difference.serialized_before,
      "serialized_after" => difference.serialized_after,
      "attributes_before" => difference.attributes_before,
      "attributes_after" => difference.attributes_after,
    }
  end

  def structured_difference_payload(difference)
    if difference.is_a?(Hash)
      code = difference[:diff_code]
      return {
        "path" => difference[:path].to_s,
        "code" => DIFF_CODE_NAMES.fetch(code, code.to_s),
        "dimension" => difference[:dimension]&.to_s,
      }
    end
    {
      "path" => difference.path.to_s,
      "code" => difference.respond_to?(:code) ? difference.code.to_s : nil,
      "dimension" => difference.dimension&.to_s,
    }
  end

  def statistics_payload(statistics)
    (statistics || {}).each_with_object({}) do |(key, value), out|
      out[key.to_s] = value.is_a?(Array) ? value.map(&:to_s) : value
    end
  end

  def matching_payload(matching)
    return [] unless matching

    matches = matching.pairs.map do |left, right|
      {
        "a" => left.xpath,
        "b" => right.xpath,
        "a_label" => left.label,
        "b_label" => right.label,
      }
    end
    matches.sort_by { |match| [match["a"].to_s, match["b"].to_s] }
  end

  # Difference operation. Options:
  #   format   - xml / json / yaml / html
  #   profile  - the comparison profile name (default passes none)
  #   match    - optional custom match options (comments, attribute_order,
  #              attribute_values, text_content)
  #   algorithm - "semantic" selects the tree-diff result (operations,
  #              differences, statistics and matches); otherwise the
  #              structured DOM difference list (path, code, dimension).
  def diff(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    format = options.fetch("format").to_sym
    first = utf8(b64_decode(inputs.fetch("a")["data_b64"]))
    second = utf8(b64_decode(inputs.fetch("b")["data_b64"]))
    opts = { format: format, verbose: true }
    if options["profile"] && options["profile"] != "default"
      opts[:profile] = options["profile"].to_sym
    end
    if options["match"]
      opts[:match] = options["match"].transform_keys(&:to_sym)
                                    .transform_values(&:to_sym)
    end
    if options["algorithm"] == "semantic"
      opts[:diff_algorithm] = :semantic
      result = Canon::Comparison.equivalent?(first, second, opts)
      payload = {
        "equivalent" => result.equivalent? ? true : false,
        "operations" => result.operations.map { |op| operation_payload(op) },
        "differences" => result.differences.map { |d| semantic_difference_payload(d) },
        "statistics" => statistics_payload(result.match_options[:tree_diff_statistics]),
        "matches" => matching_payload(result.match_options[:tree_diff_matching]),
      }
    else
      result = Canon::Comparison.equivalent?(first, second, opts)
      payload = {
        "equivalent" => result.equivalent? ? true : false,
        "differences" => result.differences.map { |d| structured_difference_payload(d) },
      }
    end
    ok_output(JSON.generate(payload).b, "application/json")
  end

  # --- patch and merge-patch ------------------------------------------------

  def media_for_format(format)
    case format
    when "json" then "application/json"
    when "yaml" then "application/yaml"
    when "xml" then "application/xml"
    else "application/octet-stream"
    end
  end

  # RFC 6902 / RFC 5261 patch generation and application.
  #   kind: generate — inputs from, to -> patch operations (JSON text) or
  #                    XML patch document (bytes)
  #   kind: apply    — inputs document, patch -> canonical result bytes
  #                    (XML results are rendered in canon W1.1 form)
  def patch(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    format = options.fetch("format")
    fmt = format.to_sym
    case options["kind"]
    when "generate"
      from = utf8(b64_decode(inputs.fetch("from")["data_b64"]))
      to = utf8(b64_decode(inputs.fetch("to")["data_b64"]))
      result = Canon::Patch.generate(from, to, format: fmt)
      return ok_output(result.to_s.b, "application/xml") if fmt == :xml

      return ok_output(JSON.generate(result).b, "application/json")
    when "apply"
      document = utf8(b64_decode(inputs.fetch("document")["data_b64"]))
      patch_text = utf8(b64_decode(inputs.fetch("patch")["data_b64"]))
      result = Canon::Patch.apply(document, patch_text, format: fmt)
      if fmt == :xml
        result = Canon::Xml::C14n.canonicalize(result)
      end
      return ok_output(result.b, media_for_format(format))
    end
    { "status" => "unsupported", "reason" => "patch kind #{options['kind'].inspect}" }
  end

  # RFC 7396 JSON Merge Patch application and generation.
  #   kind: merge_patch_apply    — inputs target, patch -> canonical result
  #   kind: merge_patch_generate — inputs from, to -> merge patch object (JSON)
  def merge(case_params)
    options = case_params["options"] || {}
    inputs = case_params["inputs"] || {}
    format = options.fetch("format")
    fmt = format.to_sym
    case options["kind"]
    when "merge_patch_apply"
      target = utf8(b64_decode(inputs.fetch("target")["data_b64"]))
      patch_text = utf8(b64_decode(inputs.fetch("patch")["data_b64"]))
      result = Canon::Patch.merge_patch(target, patch_text, format: fmt)
      return ok_output(result.b, media_for_format(format))
    when "merge_patch_generate"
      from = utf8(b64_decode(inputs.fetch("from")["data_b64"]))
      to = utf8(b64_decode(inputs.fetch("to")["data_b64"]))
      result = Canon::Patch.merge_generate(from, to, format: fmt)
      return ok_output(JSON.generate(result).b, "application/json")
    end
    { "status" => "unsupported", "reason" => "merge kind #{options['kind'].inspect}" }
  end

  # --- dispatch -------------------------------------------------------------

  def execute(case_params)
    case case_params["operation"]
    when "canonicalize" then canonicalize(case_params)
    when "digest" then digest(case_params)
    when "preimage" then preimage(case_params)
    when "parse" then parse(case_params)
    when "verify" then verify(case_params)
    when "diff" then diff(case_params)
    when "patch" then patch(case_params)
    when "merge" then merge(case_params)
    else
      { "status" => "unsupported", "reason" => "operation #{case_params['operation'].inspect}" }
    end
  rescue StandardError => e
    error_payload(e)
  end
end

ConformanceCanonAdapter::OPERATIONS.each do |_op|
  # keep constants referenced
end

$stdin.each_line do |line|
  line = line.strip
  next if line.empty?

  request = begin
    JSON.parse(line)
  rescue JSON::ParserError => e
    ConformanceCanonAdapter.respond_error(nil, -32_700, "parse error: #{e.message}")
    next
  end
  id = request["id"]
  method = request["method"]
  params = request["params"] || {}

  case method
  when "initialize"
    ConformanceCanonAdapter.respond(id, {
      "protocol" => ConformanceCanonAdapter::PROTOCOL,
      "implementation" => {
        "name" => "canon",
        "version" => Canon::VERSION,
        "language" => "ruby",
        "homepage" => "https://github.com/moxml/canon",
        "digest" => ConformanceCanonAdapter.implementation_digest,
      },
      "capabilities" => ConformanceCanonAdapter::CAPABILITIES,
    })
  when "execute"
    case_params = params["case"] || {}
    ConformanceCanonAdapter.respond(id, ConformanceCanonAdapter.execute(case_params))
  when "shutdown"
    ConformanceCanonAdapter.respond(id, nil)
    break
  else
    ConformanceCanonAdapter.respond_error(id, -32_601, "unknown method #{method.inspect}")
  end
end

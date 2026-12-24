;;;; A client for the AETHER control plane in Common Lisp. Needs only SBCL and its own sb-bsd-sockets.
;;;;
;;;;   (load "aether.lisp")
;;;;   (let ((client (aether:connect :token "aek_…")))
;;;;     (aether:guest client "web" "start" :memory-mib 2048)
;;;;     (aether:run-job client "host_snapshot"))
;;;;
;;;; Objects are read as hash tables with string keys, lists as vectors, null as :null. Keyword arguments become
;;;; keys, with - written as _. It speaks plain HTTP, so use it on the same computer or through a tunnel.

(eval-when (:compile-toplevel :load-toplevel :execute) (require :sb-bsd-sockets))

(defpackage :aether
  (:use :cl)
  (:export #:connect #:get-json #:post-json #:guest #:run-job #:read-json #:write-json #:object #:field
           #:aether-error #:aether-error-status))
(in-package :aether)

(define-condition aether-error (error)
  ((status :initarg :status :reader aether-error-status) (message :initarg :message :reader aether-error-message))
  (:report (lambda (problem stream) (write-string (aether-error-message problem) stream))))

(defun fail (status text &rest parts)
  (error 'aether-error :status status :message (apply #'format nil text parts)))

;;; JSON

(defun object (&rest pairs)
  "A JSON object from keywords or strings and their values."
  (let ((table (make-hash-table :test 'equal)))
    (loop for (key value) on pairs by #'cddr
          do (setf (gethash (if (stringp key) key (substitute #\_ #\- (string-downcase key))) table) value))
    table))

(defun field (value &rest keys)
  "Follow keys and positions into a value; NIL where there is nothing."
  (dolist (key keys value)
    (setf value (typecase value
                  (hash-table (values (gethash key value)))
                  (vector (and (integerp key) (< -1 key (length value)) (aref value key)))))))

(defun write-json (value &optional (stream *standard-output*))
  (etypecase value
    (string (write-char #\" stream)
     (loop for letter across value for code = (char-code letter)
           do (cond ((find letter "\"\\") (write-char #\\ stream) (write-char letter stream))
                    ((< code 32) (format stream "\\u~4,'0x" code))
                    (t (write-char letter stream))))
     (write-char #\" stream))
    (integer (format stream "~d" value))
    (real (let ((*read-default-float-format* 'double-float)) (format stream "~f" (coerce value 'double-float))))
    ((eql t) (write-string "true" stream))
    (null (write-string "false" stream))
    ((eql :null) (write-string "null" stream))
    (vector (write-char #\[ stream)
     (loop for item across value for first = t then nil
           do (unless first (write-char #\, stream)) (write-json item stream))
     (write-char #\] stream))
    (hash-table (write-char #\{ stream)
     (loop for key being the hash-keys of value using (hash-value item) for first = t then nil
           do (unless first (write-char #\, stream)) (write-json key stream) (write-char #\: stream)
              (write-json item stream))
     (write-char #\} stream)))
  value)

(defun read-json (text)
  (let ((at 0) (depth 0))
    (labels ((peek () (if (< at (length text)) (char text at) (fail 0 "the answer ends too early")))
             (next () (prog1 (peek) (incf at)))
             (skip () (loop while (and (< at (length text)) (find (char text at) '(#\Space #\Tab #\Newline #\Return)))
                            do (incf at)))
             (expect (letter) (skip) (unless (char= (next) letter) (fail 0 "expected ~a at ~d" letter at)))
             (word (name value)
               (unless (string= name (subseq text at (min (length text) (+ at (length name)))))
                 (fail 0 "this is not JSON at ~d" at))
               (incf at (length name))
               value)
             (hex () (prog1 (parse-integer text :start at :end (+ at 4) :radix 16) (incf at 4)))
             (text ()
               (expect #\")
               (with-output-to-string (out)
                 (loop for letter = (next) until (char= letter #\")
                       do (write-char
                           (if (char/= letter #\\) letter
                               (let ((code (next)))
                                 (case code
                                   (#\n #\Newline) (#\t #\Tab) (#\r #\Return) (#\b #\Backspace) (#\f #\Page)
                                   (#\u (let ((high (hex)))
                                          (when (<= #xD800 high #xDBFF)
                                            (next) (next)
                                            (setf high (+ #x10000 (ash (- high #xD800) 10) (- (hex) #xDC00))))
                                          (code-char high)))
                                   (t code))))
                           out))))
             (digits ()
               (let ((end (or (position-if-not (lambda (letter) (find letter "+-0123456789.eE")) text :start at)
                              (length text))))
                 (when (= end at) (fail 0 "this is not JSON at ~d" at))
                 (prog1 (if (find-if (lambda (letter) (find letter ".eE")) text :start at :end end)
                            (let ((*read-default-float-format* 'double-float) (*read-eval* nil))
                              (coerce (read-from-string text t nil :start at :end end) 'double-float))
                            (parse-integer text :start at :end end))
                   (setf at end))))
             (value ()
               (when (> (incf depth) 200) (fail 0 "the answer is nested too deeply"))
               (skip)
               (prog1
                   (case (peek)
                     (#\" (text))
                     (#\{ (next) (skip)
                      (let ((table (make-hash-table :test 'equal)))
                        (if (char= (peek) #\}) (next)
                            (loop do (skip)
                                     (let ((key (text))) (expect #\:) (setf (gethash key table) (value)))
                                     (skip)
                                  while (char= (peek) #\,) do (next)
                                  finally (expect #\})))
                        table))
                     (#\[ (next) (skip)
                      (if (char= (peek) #\]) (progn (next) (vector))
                          (let ((items (loop collect (value) do (skip) while (char= (peek) #\,) do (next))))
                            (expect #\])
                            (coerce items 'vector))))
                     (#\t (word "true" t))
                     (#\f (word "false" nil))
                     (#\n (word "null" :null))
                     (t (digits)))
                 (decf depth))))
      (prog1 (value) (skip) (unless (= at (length text)) (fail 0 "something follows the answer"))))))

;;; HTTP

(defstruct (client (:constructor make-client (host port token))) host port token)

(defun connect (&key (host "127.0.0.1") (port 8787) token) (make-client host port token))

(defun request (client method path body)
  (let ((socket (make-instance 'sb-bsd-sockets:inet-socket :type :stream :protocol :tcp))
        (data (and body (sb-ext:string-to-octets (with-output-to-string (out) (write-json body out))
                                                 :external-format :utf-8)))
        (crlf (coerce '(#\Return #\Newline) 'string)))
    (unwind-protect
         (progn
           (sb-bsd-sockets:socket-connect
            socket (sb-bsd-sockets:make-inet-address (client-host client)) (client-port client))
           (let ((stream (sb-bsd-sockets:socket-make-stream socket :input t :output t :timeout 300
                                                                   :element-type '(unsigned-byte 8))))
             (write-sequence
              (sb-ext:string-to-octets
               (format nil "~a ~a HTTP/1.0~aHost: ~a:~d~aContent-Type: application/json~a~@[Authorization: Bearer ~a~a~]Content-Length: ~d~a~a"
                       method path crlf (client-host client) (client-port client) crlf crlf
                       (client-token client) (if (client-token client) crlf "") (length data) crlf crlf))
              stream)
             (when data (write-sequence data stream))
             (finish-output stream)
             (let* ((octets (loop with all = (make-array 65536 :element-type '(unsigned-byte 8) :adjustable t :fill-pointer 0)
                                  for octet = (read-byte stream nil) while octet do (vector-push-extend octet all)
                                  finally (return (coerce all '(simple-array (unsigned-byte 8) (*))))))
                    (text (sb-ext:octets-to-string octets :external-format '(:utf-8 :replacement #\?)))
                    (split (search (concatenate 'string crlf crlf) text)))
               (unless split (fail 0 "the control plane did not answer"))
               (values (parse-integer text :start 9 :end 12) (subseq text (+ split 4))))))
      (sb-bsd-sockets:socket-close socket))))

(defun answer (client method path &optional body)
  (multiple-value-bind (status text) (request client method path body)
    (let ((value (read-json text)))
      (unless (<= 200 status 299) (fail status "~a" (or (field value "error") text)))
      value)))

(defun get-json (client path) (answer client "GET" path))
(defun post-json (client path &rest pairs) (answer client "POST" path (apply #'object pairs)))
(defun guest (client name action &rest pairs)
  (apply #'post-json client (format nil "/api/vms/~a/~a" name action) pairs))

(defun run-job (client kind &key (payload (object)) (timeout 600))
  "Submit a job and wait for its end. Returns its result."
  (let ((path (format nil "/api/jobs/~a" (field (post-json client "/api/jobs" :kind kind :payload payload) "id"))))
    (loop with end = (+ (get-universal-time) timeout)
          for job = (get-json client path) for state = (field job "status")
          do (cond ((string= state "completed") (return (field job "result")))
                   ((find state '("failed" "cancelled") :test #'string=)
                    (fail 409 "~a ~a: ~a" kind state (field job "error")))
                   ((> (get-universal-time) end) (fail 408 "~a did not end in time" kind)))
             (sleep 0.3))))
